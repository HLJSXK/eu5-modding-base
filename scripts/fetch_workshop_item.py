#!/usr/bin/env python3
"""Read-only Steam Workshop item fetcher (raw BBCode descriptions, title, tags)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

APP_ID = 3450310
UGC_DESCRIPTION_MAX_BYTES = 8000
MAX_UINT64 = (1 << 64) - 1
API_KEY_ENV_VAR = "STEAM_WEB_API_KEY"

PUBLISHED_FILE_DETAILS_URL = (
    "https://api.steampowered.com/IPublishedFileService/GetDetails/v1/"
)
REMOTE_STORAGE_DETAILS_URL = (
    "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
)

# Valve ELanguage enumeration (0..29) used by IPublishedFileService/GetDetails/v1/.
STEAM_LANGUAGES: dict[str, int] = {
    "english": 0,
    "german": 1,
    "french": 2,
    "italian": 3,
    "koreana": 4,
    "spanish": 5,
    "schinese": 6,
    "tchinese": 7,
    "russian": 8,
    "thai": 9,
    "japanese": 10,
    "portuguese": 11,
    "polish": 12,
    "danish": 13,
    "dutch": 14,
    "finnish": 15,
    "norwegian": 16,
    "swedish": 17,
    "hungarian": 18,
    "czech": 19,
    "romanian": 20,
    "turkish": 21,
    "brazilian": 22,
    "bulgarian": 23,
    "greek": 24,
    "arabic": 25,
    "ukrainian": 26,
    "latam": 27,
    "vietnamese": 28,
    "indonesian": 29,
}

LANGUAGE_ALIASES: dict[str, str] = {
    "en": "english",
    "zh": "schinese",
    "zh-cn": "schinese",
    "zh_cn": "schinese",
    "simp_chinese": "schinese",
    "zh-tw": "tchinese",
    "zh_tw": "tchinese",
    "korean": "koreana",
}

_KEY_QUERY_RE = re.compile(r"(?i)([?&]key=)[^&\s\"']+")


class ToolError(RuntimeError):
    """Raised when CLI input, credentials, or Steam Web API responses are invalid."""


def item_number(raw: str) -> int:
    """Validate an unsigned 64-bit positive Steam Workshop item ID."""
    text = str(raw).strip()
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"Expected positive Workshop item ID, got {raw!r}.")
    value = int(text, 10)
    if value <= 0 or value > MAX_UINT64:
        raise argparse.ArgumentTypeError(
            f"Workshop item ID must be in 1..{MAX_UINT64}, got {raw!r}."
        )
    return value


def resolve_language(raw: str) -> tuple[str, int]:
    """Resolve a Steam language name or alias to `(canonical_name, elanguage_id)`."""
    if not isinstance(raw, str) or not raw.strip():
        raise ToolError("Language must be a non-empty string.")
    normalized = raw.strip().lower()
    canonical = LANGUAGE_ALIASES.get(normalized, normalized)
    if canonical not in STEAM_LANGUAGES:
        aliases = ", ".join(sorted(LANGUAGE_ALIASES))
        raise ToolError(
            f"Unsupported Steam language {raw!r}. Use a canonical Steam language "
            f"(e.g. english, schinese, tchinese, koreana) or alias ({aliases})."
        )
    return canonical, STEAM_LANGUAGES[canonical]


def _read_windows_user_env(var_name: str = API_KEY_ENV_VAR) -> str | None:
    """Read `HKCU\\Environment\\<var_name>` on Windows when available."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as reg_key:
            value, _ = winreg.QueryValueEx(reg_key, var_name)
    except OSError:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def read_api_key(
    env: Mapping[str, str] | None = None,
    registry_reader: Callable[[], str | None] | None = None,
) -> str | None:
    """Return `STEAM_WEB_API_KEY` from process env first, then User registry."""
    mapping = os.environ if env is None else env
    raw_env = mapping.get(API_KEY_ENV_VAR)
    if isinstance(raw_env, str) and raw_env.strip():
        return raw_env.strip()

    reader = _read_windows_user_env if registry_reader is None else registry_reader
    reg_value = reader()
    if isinstance(reg_value, str) and reg_value.strip():
        return reg_value.strip()
    return None


def redact_secret(message: Any, secret: str = "") -> str:
    """Scrub API keys and URL `key=` query parameters from error/log text."""
    text = str(message)
    text = _KEY_QUERY_RE.sub(r"\1<REDACTED>", text)
    if isinstance(secret, str) and secret.strip():
        cleaned = secret.strip()
        variants = {
            cleaned,
            urllib.parse.quote(cleaned, safe=""),
            urllib.parse.quote_plus(cleaned),
        }
        for token in sorted(variants, key=len, reverse=True):
            if token:
                text = text.replace(token, "<REDACTED>")
    return text


def _validate_timeout(timeout: float) -> float:
    """Validate request timeout within `(0, 300]` seconds."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ToolError(f"Timeout must be a number in (0, 300], got {timeout!r}.")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0 or value > 300:
        raise ToolError(f"Timeout must be in (0, 300] seconds, got {timeout!r}.")
    return value


def _extract_detail_entry(
    payload: Any,
    item_id: int,
    canonical_lang: str,
    secret: str = "",
) -> dict[str, Any]:
    """Validate decoded Steam JSON response and return the single detail dict."""
    if not isinstance(payload, dict):
        raise ToolError("Steam Web API JSON root must be an object.")
    response = payload.get("response")
    if not isinstance(response, dict):
        raise ToolError("Steam Web API JSON missing 'response' object.")
    details = response.get("publishedfiledetails")
    if not isinstance(details, list) or not details:
        raise ToolError(
            f"Steam Web API returned no publishedfiledetails for item {item_id}."
        )
    entry = details[0]
    if not isinstance(entry, dict):
        raise ToolError("Steam Web API detail entry must be an object.")
    result = entry.get("result")
    if result != 1:
        raise ToolError(
            redact_secret(
                f"Steam Web API returned result={result!r} for item {item_id} "
                f"(language={canonical_lang}).",
                secret,
            )
        )
    return entry


def _format_utc(timestamp: Any) -> str | None:
    """Format UNIX epoch seconds as ISO-8601 UTC string."""
    if isinstance(timestamp, bool):
        return None
    if isinstance(timestamp, (int, float)) and timestamp > 0:
        return dt.datetime.fromtimestamp(int(timestamp), tz=dt.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    return None


def _execute_request(
    request: urllib.request.Request,
    *,
    timeout: float,
    opener: Callable[..., Any],
    secret: str = "",
) -> Any:
    """Perform HTTP request via `opener`, decode JSON, and redact any errors."""
    try:
        with opener(request, timeout=timeout) as response:
            raw_bytes = response.read()
    except urllib.error.HTTPError as exc:
        raise ToolError(
            f"Steam Web API HTTP {exc.code}: {redact_secret(exc.reason, secret)}"
        ) from None
    except urllib.error.URLError as exc:
        raise ToolError(
            f"Steam Web API network error: {redact_secret(exc.reason, secret)}"
        ) from None
    except (OSError, TimeoutError, ValueError) as exc:
        raise ToolError(
            f"Steam Web API request failed: {redact_secret(exc, secret)}"
        ) from None

    try:
        text = raw_bytes.decode("utf-8") if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes)
        return json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ToolError(
            f"Invalid JSON from Steam Web API: {redact_secret(exc, secret)}"
        ) from None


def fetch_item_details(
    item_id: int,
    language: str = "english",
    *,
    timeout: float = 30.0,
    api_key: str | None = None,
    opener: Callable[..., Any] | None = None,
    key_reader: Callable[[], str | None] | None = None,
) -> dict[str, Any]:
    """Fetch a Workshop item's raw BBCode description and metadata.

    When `api_key` is omitted (`None`), reads `STEAM_WEB_API_KEY` from process env
    or Windows `HKCU\\Environment` (unless `key_reader` overrides). Passing `api_key=""`
    forces unauthenticated mode (supported only for `english`).
    """
    if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id <= 0 or item_id > MAX_UINT64:
        raise ToolError(f"Workshop item ID must be a positive 64-bit integer, got {item_id!r}.")
    canonical_lang, language_id = resolve_language(language)
    valid_timeout = _validate_timeout(timeout)
    active_opener = urllib.request.urlopen if opener is None else opener

    if api_key is None:
        resolved_key = read_api_key() if key_reader is None else key_reader()
        resolved_key = resolved_key.strip() if isinstance(resolved_key, str) and resolved_key.strip() else None
    else:
        resolved_key = api_key.strip() if isinstance(api_key, str) and api_key.strip() else None

    if resolved_key:
        source = "IPublishedFileService/GetDetails/v1"
        query = urllib.parse.urlencode(
            {
                "key": resolved_key,
                "publishedfileids[0]": str(item_id),
                "language": str(language_id),
            }
        )
        request = urllib.request.Request(
            f"{PUBLISHED_FILE_DETAILS_URL}?{query}",
            method="GET",
        )
        payload = _execute_request(
            request,
            timeout=valid_timeout,
            opener=active_opener,
            secret=resolved_key,
        )
        entry = _extract_detail_entry(payload, item_id, canonical_lang, secret=resolved_key)
        description = entry.get("file_description")
        if description is None:
            description = entry.get("description")
        description_text = "" if description is None else str(description)
        returned_lang = entry.get("language")
    else:
        if canonical_lang != "english":
            raise ToolError(
                f"Fetching Workshop language '{canonical_lang}' requires {API_KEY_ENV_VAR} "
                "(set in process env or Windows User Environment). "
                "Unauthenticated fallback only supports English."
            )
        source = "ISteamRemoteStorage/GetPublishedFileDetails/v1"
        form_bytes = urllib.parse.urlencode(
            {
                "itemcount": "1",
                "publishedfileids[0]": str(item_id),
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            REMOTE_STORAGE_DETAILS_URL,
            data=form_bytes,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        payload = _execute_request(request, timeout=valid_timeout, opener=active_opener)
        entry = _extract_detail_entry(payload, item_id, canonical_lang)
        description = entry.get("description")
        if description is None:
            description = entry.get("file_description")
        description_text = "" if description is None else str(description)
        returned_lang = 0

    utf8_bytes = len(description_text.encode("utf-8"))
    raw_tags = entry.get("tags")
    tags = [
        str(tag_obj["tag"])
        for tag_obj in (raw_tags if isinstance(raw_tags, list) else [])
        if isinstance(tag_obj, dict) and "tag" in tag_obj
    ]
    consumer_appid = entry.get("consumer_appid")
    if consumer_appid is None:
        consumer_appid = entry.get("consumer_app_id")
    time_updated = entry.get("time_updated")

    raw_id = entry.get("publishedfileid", item_id)
    parsed_id = int(raw_id) if str(raw_id).isdigit() else item_id
    visibility = entry.get("visibility")
    parsed_visibility = (
        visibility
        if isinstance(visibility, int) and not isinstance(visibility, bool)
        else None
    )

    return {
        "item_id": parsed_id,
        "source": source,
        "language": canonical_lang,
        "language_id": language_id,
        "returned_language_id": returned_lang,
        "title": "" if entry.get("title") is None else str(entry.get("title")),
        "description": description_text,
        "utf8_bytes": utf8_bytes,
        "ugc_limit_bytes": UGC_DESCRIPTION_MAX_BYTES,
        "exceeds_ugc_8000_byte_limit": utf8_bytes > UGC_DESCRIPTION_MAX_BYTES,
        "consumer_appid": consumer_appid,
        "creator": str(entry["creator"]) if entry.get("creator") is not None else None,
        "visibility": parsed_visibility,
        "hcontent_file": (
            str(entry["hcontent_file"]) if entry.get("hcontent_file") is not None else None
        ),
        "hcontent_preview": (
            str(entry["hcontent_preview"])
            if entry.get("hcontent_preview") is not None
            else None
        ),
        "file_size": entry.get("file_size"),
        "preview_file_size": entry.get("preview_file_size"),
        "revision": entry.get("revision"),
        "revision_change_number": entry.get("revision_change_number"),
        "time_updated": time_updated,
        "time_updated_utc": _format_utc(time_updated),
        "tags": tags,
        "result": entry.get("result"),
    }


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch read-only Steam Workshop item metadata and raw BBCode description. "
            "Reads STEAM_WEB_API_KEY from env or Windows HKCU\\Environment without echoing it."
        )
    )
    parser.add_argument(
        "--item-id",
        required=True,
        type=item_number,
        help="Steam Workshop PublishedFileId (positive integer).",
    )
    parser.add_argument(
        "--lang",
        default="english",
        help=(
            "Target localization language (default: english). "
            "Examples: english/en, schinese/zh/zh-cn, tchinese/zh-tw, koreana/korean."
        ),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output path to save raw BBCode description (UTF-8 without BOM).",
    )
    output_mode = parser.add_mutually_exclusive_group()
    output_mode.add_argument(
        "--description-only",
        action="store_true",
        help="Print only the raw BBCode description to stdout.",
    )
    output_mode.add_argument(
        "--json",
        action="store_true",
        help="Print the full normalized JSON result to stdout.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP timeout in seconds (0 < timeout <= 300, default: 30).",
    )
    return parser


def _print_summary(record: Mapping[str, Any], out_path: Path | None) -> None:
    """Print a concise human-readable report without exposing any secrets."""
    tags_text = ", ".join(record.get("tags", [])) or "(none)"
    lines = [
        f"Item ID: {record['item_id']}",
        f"Source: {record['source']}",
        (
            f"Language: {record['language']} "
            f"(requested id={record['language_id']}, "
            f"returned id={record['returned_language_id']})"
        ),
        f"Title: {record['title']}",
        f"Description UTF-8 bytes: {record['utf8_bytes']} / {record['ugc_limit_bytes']}",
        f"Tags: {tags_text}",
        f"Updated (UTC): {record.get('time_updated_utc') or 'unknown'}",
    ]
    if record.get("exceeds_ugc_8000_byte_limit"):
        lines.append(
            f"WARNING: Description exceeds {record['ugc_limit_bytes']}-byte Steamworks UGC limit "
            f"({record['utf8_bytes']} bytes)."
        )
    returned_lang = record.get("returned_language_id")
    if returned_lang is not None and returned_lang != record["language_id"]:
        lines.append(
            f"NOTE: Steam returned language id={returned_lang} instead of requested "
            f"id={record['language_id']}; localized entry may be missing and fell back."
        )
    if out_path is not None:
        lines.append(f"Saved description to: {out_path}")
    else:
        lines.extend(["--- Description (raw BBCode) ---", record["description"]])
    print("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        record = fetch_item_details(
            args.item_id,
            language=args.lang,
            timeout=args.timeout,
        )
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(record["description"], encoding="utf-8", newline="\n")

        if record["exceeds_ugc_8000_byte_limit"] and (args.json or args.description_only):
            print(
                f"WARNING: Description exceeds {record['ugc_limit_bytes']}-byte "
                f"Steamworks UGC limit ({record['utf8_bytes']} bytes).",
                file=sys.stderr,
            )

        if args.json:
            print(json.dumps(record, ensure_ascii=False, indent=2))
        elif args.description_only:
            print(record["description"])
        else:
            _print_summary(record, args.out)
        return 0
    except ToolError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
