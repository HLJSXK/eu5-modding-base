#!/usr/bin/env python3
"""Unified EU5 Steam Workshop validator, inspector, differ, and granular updater.

Combines:
- Read / diff / pull / readback verification via Steam Web API
  (IPublishedFileService/GetDetails/v1 with integer ELanguage and
  unauthenticated ISteamRemoteStorage English fallback, strictly following
  the non-exposure protocol for STEAM_WEB_API_KEY).
- Offline validation against verified Steamworks SDK limits.
- Granular per-language writes via EU5's installed binaries/steam_api64.dll
  (description-only, title-only, tags-only, thumbnail-only, visibility-only,
  or full content+metadata updates without re-uploading untouched fields).
"""

from __future__ import annotations

import argparse
import ctypes as ct
import difflib
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_workshop_item as fwi  # noqa: E402
import update_workshop_tags as uwt  # noqa: E402

APP_ID = fwi.APP_ID
INVALID_HANDLE = uwt.INVALID_HANDLE
U64, U32, I32, PTR, BOOL = uwt.U64, uwt.U32, uwt.I32, uwt.PTR, uwt.BOOL

# Verified against Steamworks SDK 1.53 C buffers in steam_wrap.cxx / isteamugc.h.
TITLE_MAX_UTF8_BYTES = 128
DESCRIPTION_MAX_UTF8_BYTES = 7999
DESCRIPTION_WARN_UTF8_BYTES = 7500
CHANGE_NOTE_MAX_UTF8_BYTES = 7999
PREVIEW_MAX_BYTES = 1024 * 1024
ALLOWED_PREVIEW_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif"}

VISIBILITY_MAP: dict[str, int] = {
    "public": 0,
    "friends": 1,
    "private": 2,
    "unlisted": 3,
}
VISIBILITY_NAMES: dict[int, str] = {v: k for k, v in VISIBILITY_MAP.items()}

UPDATE_STATUS_NAMES: dict[int, str] = {
    0: "Invalid",
    1: "PreparingConfig",
    2: "PreparingContent",
    3: "UploadingContent",
    4: "UploadingPreviewFile",
    5: "CommittingChanges",
}

BBCODE_VERBATIM_TAGS = {"noparse", "code"}
BBCODE_IGNORE_BALANCE_TAGS = {"*", "hr"}
BBCODE_PAIRED_TAGS = {
    "b",
    "i",
    "u",
    "strike",
    "h1",
    "h2",
    "h3",
    "list",
    "olist",
    "quote",
    "spoiler",
    "table",
    "tr",
    "th",
    "td",
    "url",
    "img",
}
_BBCODE_TAG_RE = re.compile(r"\[(/?)([a-zA-Z*][a-zA-Z0-9]*)(?:=[^\]\n]*)?\]")


class WorkshopError(RuntimeError):
    """Actionable Workshop manager error that suppresses noisy tracebacks."""


KNOWN_ERRORS = (WorkshopError, fwi.ToolError, uwt.ToolError)


def normalize_newlines(text: str) -> str:
    """Convert CRLF and lone CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def load_description_file(path: Path, *, keep_crlf: bool = False) -> str:
    """Read a UTF-8 (BOM-tolerant) description file and validate encoding/NUL safety."""
    if not path.is_file():
        raise WorkshopError(f"Description file not found: {path}")
    raw = path.read_bytes()
    if b"\x00" in raw:
        raise WorkshopError(f"Description file contains NUL bytes: {path}")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise WorkshopError(f"Description file is not valid UTF-8 ({path}): {exc}") from None
    return text if keep_crlf else normalize_newlines(text)


def load_change_note(
    change_note: str | None,
    change_note_file: Path | None,
    *,
    keep_crlf: bool = False,
) -> str | None:
    """Resolve optional change note from inline text or a file."""
    if change_note is not None and change_note_file is not None:
        raise WorkshopError("Pass either --change-note or --change-note-file, not both.")
    if change_note_file is not None:
        return load_description_file(change_note_file, keep_crlf=keep_crlf)
    if change_note is None:
        return None
    if "\x00" in change_note:
        raise WorkshopError("Change note cannot contain NUL bytes.")
    return change_note if keep_crlf else normalize_newlines(change_note)


def parse_lang_assignment(raw: str, *, flag: str) -> tuple[str, int, str]:
    """Parse `<lang>=<value>` and resolve `<lang>` via Steam language aliases."""
    if "=" not in raw:
        raise WorkshopError(
            f"{flag} expects <lang>=<value> (for example zh=docs/desc_zh.txt), got {raw!r}."
        )
    raw_lang, value = raw.split("=", 1)
    canonical, lang_id = fwi.resolve_language(raw_lang)
    return canonical, lang_id, value


def parse_lang_paths(
    items: list[str] | None,
    *,
    flag: str,
) -> dict[str, Path]:
    """Parse repeatable `<lang>=<path>` flags without silently dropping duplicates."""
    parsed: dict[str, Path] = {}
    for raw in items or []:
        canonical, _, value = parse_lang_assignment(raw, flag=flag)
        text = value.strip()
        if not text:
            raise WorkshopError(f"{flag} path for '{canonical}' cannot be empty.")
        if canonical in parsed:
            raise WorkshopError(f"Duplicate language '{canonical}' in {flag}.")
        parsed[canonical] = Path(text)
    return parsed


def parse_lang_texts(
    items: list[str] | None,
    *,
    flag: str,
) -> dict[str, str]:
    """Parse repeatable `<lang>=<text>` flags without silently dropping duplicates."""
    parsed: dict[str, str] = {}
    for raw in items or []:
        canonical, _, value = parse_lang_assignment(raw, flag=flag)
        if canonical in parsed:
            raise WorkshopError(f"Duplicate language '{canonical}' in {flag}.")
        parsed[canonical] = value
    return parsed


def parse_lang_list(raw: str | None) -> list[str]:
    """Parse comma-separated language codes into deduplicated canonical names."""
    if raw is None:
        return ["english", "schinese"] if fwi.read_api_key() else ["english"]
    resolved: list[str] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        canonical, _ = fwi.resolve_language(cleaned)
        if canonical not in resolved:
            resolved.append(canonical)
    if not resolved:
        raise WorkshopError("--lang must contain at least one Steam language code.")
    return resolved


def validate_timeout(timeout: float) -> float:
    """Ensure HTTP/Steam timeouts stay within finite `(0, 300]` seconds."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise WorkshopError(f"Timeout must be a number in (0, 300], got {timeout!r}.")
    value = float(timeout)
    if not math.isfinite(value) or value <= 0 or value > 300:
        raise WorkshopError(f"Timeout must be between 0 and 300 seconds, got {timeout!r}.")
    return value


def check_bbcode_balance(text: str) -> list[str]:
    """Check pairing of Steam BBCode tags, ignoring literal `[code]`/`[noparse]` interiors."""
    warnings: list[str] = []
    stack: list[tuple[str, int]] = []
    verbatim: tuple[str, int] | None = None

    for match in _BBCODE_TAG_RE.finditer(text):
        closing = bool(match.group(1))
        tag = match.group(2).lower()
        line_no = text.count("\n", 0, match.start()) + 1

        if verbatim is not None:
            v_tag, _ = verbatim
            if closing and tag == v_tag:
                verbatim = None
            continue

        if tag in BBCODE_VERBATIM_TAGS:
            if not closing:
                verbatim = (tag, line_no)
            else:
                warnings.append(f"Unexpected closing [/{tag}] outside verbatim block (line {line_no}).")
            continue

        if tag in BBCODE_IGNORE_BALANCE_TAGS or tag not in BBCODE_PAIRED_TAGS:
            continue

        if not closing:
            stack.append((tag, line_no))
            continue

        if not stack:
            warnings.append(f"Unexpected closing [/{tag}] at line {line_no}.")
            continue

        if stack[-1][0] == tag:
            stack.pop()
            continue

        matching_idx = None
        for idx in range(len(stack) - 1, -1, -1):
            if stack[idx][0] == tag:
                matching_idx = idx
                break

        if matching_idx is None:
            open_tag, open_line = stack[-1]
            warnings.append(
                f"Mismatched closing [/{tag}] at line {line_no} "
                f"(currently open: [{open_tag}] from line {open_line})."
            )
            continue

        while len(stack) - 1 > matching_idx:
            unclosed_tag, unclosed_line = stack.pop()
            warnings.append(
                f"Unclosed [{unclosed_tag}] opened at line {unclosed_line} "
                f"before [/{tag}] at line {line_no}."
            )
        stack.pop()

    if verbatim is not None:
        v_tag, v_line = verbatim
        warnings.append(f"Unclosed verbatim [{v_tag}] opened at line {v_line}.")

    while stack:
        unclosed_tag, unclosed_line = stack.pop()
        warnings.append(f"Unclosed [{unclosed_tag}] opened at line {unclosed_line}.")

    return warnings


def validate_tags_explicit(raw_tags: list[str], definitions: Path) -> list[str]:
    """Validate explicit tag names using the exact rules of `read_tags`."""
    if not raw_tags:
        raise uwt.ToolError("Tags list must be non-empty; refusing to clear all categories.")
    allowed = {
        tag["SteamRef"]
        for tag in json.loads(definitions.read_text(encoding="utf-8-sig"))["tags"]
    }
    for tag in raw_tags:
        if not isinstance(tag, str) or not tag or tag != tag.strip():
            raise uwt.ToolError("Each tag must be a non-empty string without surrounding whitespace.")
        if len(tag.encode("utf-8")) > 255 or "," in tag or not tag.isprintable():
            raise uwt.ToolError(f"Invalid Steam tag: {tag!r}")
        if tag not in allowed:
            raise uwt.ToolError(f"Unknown EU5 category {tag!r}; use the exact SteamRef spelling.")
    if len(raw_tags) != len(set(raw_tags)):
        raise uwt.ToolError("Duplicate tags specified.")
    return list(raw_tags)


def resolve_tags_input(
    *,
    metadata_path: Path | None,
    tags_csv: str | None,
    definitions: Path,
) -> list[str] | None:
    """Resolve mutually exclusive `--metadata` vs `--tags` against EU5 definitions."""
    if metadata_path is not None and tags_csv is not None:
        raise WorkshopError("Pass either --metadata or --tags, not both.")
    if metadata_path is not None:
        resolved = metadata_path.resolve()
        if not resolved.is_file():
            raise uwt.ToolError(f"Metadata file not found: {resolved}")
        return uwt.read_tags(resolved, definitions)
    if tags_csv is not None:
        tags = [part.strip() for part in tags_csv.split(",") if part.strip()]
        return validate_tags_explicit(tags, definitions)
    return None


def validate_spec(
    *,
    descriptions: Mapping[str, Path] | None = None,
    titles: Mapping[str, str] | None = None,
    metadata_path: Path | None = None,
    tags_csv: str | None = None,
    thumbnail_path: Path | None = None,
    visibility: str | None = None,
    content_dir: Path | None = None,
    change_note: str | None = None,
    definitions: Path | None = None,
    keep_crlf: bool = False,
    strict_bbcode: bool = False,
) -> dict[str, Any]:
    """Validate all requested local Workshop update inputs offline."""
    errors: list[str] = []
    warnings: list[str] = []
    defs_path = (
        definitions
        if definitions is not None
        else BASE_ROOT / "reference_game_files/game/main_menu/create_mod_tags.json"
    )

    desc_records: dict[str, dict[str, Any]] = {}
    for lang, path in (descriptions or {}).items():
        canonical, _ = fwi.resolve_language(lang)
        try:
            text = load_description_file(path, keep_crlf=keep_crlf)
        except KNOWN_ERRORS as exc:
            errors.append(str(exc))
            continue
        utf8_bytes = len(text.encode("utf-8"))
        bb_warnings = check_bbcode_balance(text)
        remaining = DESCRIPTION_MAX_UTF8_BYTES - utf8_bytes
        if not text.strip():
            errors.append(f"Description for '{canonical}' is empty ({path}).")
        elif utf8_bytes > DESCRIPTION_MAX_UTF8_BYTES:
            errors.append(
                f"Description for '{canonical}' exceeds Steamworks {DESCRIPTION_MAX_UTF8_BYTES}-byte "
                f"UGC limit ({utf8_bytes} bytes, over by {utf8_bytes - DESCRIPTION_MAX_UTF8_BYTES}): {path}"
            )
        elif utf8_bytes >= DESCRIPTION_WARN_UTF8_BYTES:
            warnings.append(
                f"Description for '{canonical}' is near the limit: "
                f"{utf8_bytes} / {DESCRIPTION_MAX_UTF8_BYTES} bytes ({remaining} remaining)."
            )
        for bb_warn in bb_warnings:
            msg = f"BBCode [{canonical}]: {bb_warn}"
            if strict_bbcode:
                errors.append(msg)
            else:
                warnings.append(msg)
        desc_records[canonical] = {
            "path": str(path),
            "text": text,
            "utf8_bytes": utf8_bytes,
            "limit_bytes": DESCRIPTION_MAX_UTF8_BYTES,
            "remaining_bytes": remaining,
            "bbcode_warnings": bb_warnings,
        }

    title_records: dict[str, dict[str, Any]] = {}
    for lang, raw_title in (titles or {}).items():
        canonical, _ = fwi.resolve_language(lang)
        if "\x00" in raw_title or "\n" in raw_title or "\r" in raw_title:
            errors.append(f"Title for '{canonical}' must be a single line without NUL or newlines.")
            continue
        utf8_bytes = len(raw_title.encode("utf-8"))
        if not raw_title.strip():
            errors.append(f"Title for '{canonical}' cannot be empty.")
        elif utf8_bytes > TITLE_MAX_UTF8_BYTES:
            errors.append(
                f"Title for '{canonical}' exceeds {TITLE_MAX_UTF8_BYTES}-byte limit ({utf8_bytes} bytes)."
            )
        title_records[canonical] = {
            "text": raw_title,
            "utf8_bytes": utf8_bytes,
            "limit_bytes": TITLE_MAX_UTF8_BYTES,
        }

    resolved_tags: list[str] | None = None
    if metadata_path is not None or tags_csv is not None:
        try:
            resolved_tags = resolve_tags_input(
                metadata_path=metadata_path,
                tags_csv=tags_csv,
                definitions=defs_path,
            )
        except KNOWN_ERRORS as exc:
            errors.append(str(exc))

    thumb_record: dict[str, Any] | None = None
    if thumbnail_path is not None:
        resolved_thumb = thumbnail_path.resolve()
        if not resolved_thumb.is_file():
            errors.append(f"Thumbnail file not found: {resolved_thumb}")
        else:
            suffix = resolved_thumb.suffix.lower()
            size = resolved_thumb.stat().st_size
            if suffix not in ALLOWED_PREVIEW_SUFFIXES:
                allowed_list = ", ".join(sorted(ALLOWED_PREVIEW_SUFFIXES))
                errors.append(
                    f"Thumbnail {resolved_thumb.name} must use one of [{allowed_list}]."
                )
            if size <= 0:
                errors.append(f"Thumbnail file is empty: {resolved_thumb}")
            elif size > PREVIEW_MAX_BYTES:
                errors.append(
                    f"Thumbnail exceeds 1 MiB ({PREVIEW_MAX_BYTES} bytes) limit: "
                    f"{size} bytes ({resolved_thumb})."
                )
            thumb_record = {
                "path": str(resolved_thumb),
                "bytes": size,
                "limit_bytes": PREVIEW_MAX_BYTES,
            }

    vis_id: int | None = None
    vis_name: str | None = None
    if visibility is not None:
        vis_name = visibility.strip().lower()
        if vis_name not in VISIBILITY_MAP:
            choices = ", ".join(VISIBILITY_MAP)
            errors.append(f"Invalid visibility {visibility!r}; choose from {choices}.")
        else:
            vis_id = VISIBILITY_MAP[vis_name]

    content_record: dict[str, Any] | None = None
    if content_dir is not None:
        resolved_dir = content_dir.resolve()
        meta_file = resolved_dir / ".metadata" / "metadata.json"
        if not resolved_dir.is_dir():
            errors.append(f"Content directory not found: {resolved_dir}")
        elif not meta_file.is_file():
            errors.append(f"Content directory missing .metadata/metadata.json: {resolved_dir}")
        else:
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8-sig"))
                if not isinstance(meta, dict) or meta.get("game_id") != "eu5":
                    errors.append(f"Content metadata must have game_id='eu5': {meta_file}")
                elif not str(meta.get("name", "")).strip() or not str(meta.get("version", "")).strip():
                    errors.append(f"Content metadata missing name or version: {meta_file}")
                else:
                    content_record = {
                        "path": str(resolved_dir),
                        "mod_name": str(meta["name"]),
                        "version": str(meta["version"]),
                    }
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                errors.append(f"Failed to read content metadata ({meta_file}): {exc}")

    note_record: dict[str, Any] | None = None
    if change_note is not None:
        note_bytes = len(change_note.encode("utf-8"))
        if note_bytes > CHANGE_NOTE_MAX_UTF8_BYTES:
            errors.append(
                f"Change note exceeds {CHANGE_NOTE_MAX_UTF8_BYTES}-byte limit ({note_bytes} bytes)."
            )
        note_record = {
            "text": change_note,
            "utf8_bytes": note_bytes,
            "limit_bytes": CHANGE_NOTE_MAX_UTF8_BYTES,
        }

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "descriptions": desc_records,
        "titles": title_records,
        "tags": resolved_tags,
        "visibility": vis_name,
        "visibility_id": vis_id,
        "thumbnail": thumb_record,
        "content_dir": content_record,
        "change_note": note_record,
    }


class ItemDetailsV021(ct.Structure):
    """Steamworks SDK 1.60+ ISteamUGC_v021 SteamUGCDetails_t layout (adds total_files_size)."""

    _pack_ = 8
    _fields_ = [*uwt.ItemDetails._fields_, ("total_files_size", U64)]


def resolve_steam_dll(
    steam_dll: Path | None = None,
    game_dir: Path | None = None,
    search_root: Path | None = None,
) -> Path:
    """Resolve the Steamworks `steam_api64.dll` path in deterministic precedence order."""
    if steam_dll is not None:
        resolved = steam_dll.resolve()
        if not resolved.is_file():
            raise WorkshopError(f"Steam API DLL not found: {resolved}")
        return resolved

    env_dll = os.environ.get("STEAM_API_DLL", "").strip()
    if env_dll:
        resolved = Path(env_dll).resolve()
        if not resolved.is_file():
            raise WorkshopError(f"STEAM_API_DLL does not exist: {resolved}")
        return resolved

    if game_dir is None:
        workspace_dll = ((search_root or Path.cwd()) / ".workshop" / "bin" / "steam_api64.dll").resolve()
        if workspace_dll.is_file():
            return workspace_dll

    return (uwt.find_game(game_dir) / "binaries" / "steam_api64.dll").resolve()


class WorkshopSteamClient:
    """Granular Steamworks ISteamUGC client supporting verified v021 and v016 DLL ABIs."""

    def __init__(self, dll_or_game: Path, timeout: float = 60.0):
        self.game = dll_or_game
        resolved = dll_or_game.resolve()
        if resolved.suffix.lower() == ".dll" or resolved.is_file():
            self.dll_path = resolved
        else:
            self.dll_path = (resolved / "binaries" / "steam_api64.dll").resolve()
        self.timeout = validate_timeout(timeout)
        self.initialized = False
        self.abi_version = "v016"
        self.details_cls: type[ct.Structure] = uwt.ItemDetails
        self.temp: tempfile.TemporaryDirectory[str] | None = None
        self.dll_directory: Any = None
        self.saved_cwd: Path | None = None
        self.saved_env: dict[str, str | None] = {}
        self.api: dict[str, Any] = {}
        self.ugc = self.utils = self.user = 0
        self.account_id = 0

    def bind(self, name: str, restype: Any, *argtypes: Any) -> Any:
        try:
            fn = getattr(self.dll, name)
        except AttributeError as exc:
            raise WorkshopError(
                f"Installed Steam DLL lacks {name}; its ABI needs review before use."
            ) from exc
        fn.restype, fn.argtypes = restype, list(argtypes)
        return fn

    def __enter__(self) -> WorkshopSteamClient:
        if sys.platform != "win32" or ct.sizeof(PTR) != 8:
            raise WorkshopError(
                "Steam client write operations require Windows and a 64-bit Python interpreter."
            )
        try:
            dll_path = self.dll_path
            if not dll_path.is_file():
                raise WorkshopError(f"Steam API DLL not found: {dll_path}")
            self.dll_directory = os.add_dll_directory(str(dll_path.parent))
            self.dll = ct.CDLL(str(dll_path))
            self.shutdown = self.bind("SteamAPI_Shutdown", None)
            self.run_callbacks = self.bind("SteamAPI_RunCallbacks", None)

            has_v021 = all(
                hasattr(self.dll, sym)
                for sym in (
                    "SteamAPI_InitFlat",
                    "SteamAPI_SteamUGC_v021",
                    "SteamAPI_SteamUser_v023",
                    "SteamAPI_SteamUtils_v010",
                )
            )
            has_v016 = all(
                hasattr(self.dll, sym)
                for sym in (
                    "SteamAPI_Init",
                    "SteamAPI_SteamUGC_v016",
                    "SteamAPI_SteamUser_v021",
                    "SteamAPI_SteamUtils_v010",
                )
            )
            if has_v021:
                self.abi_version = "v021"
                self.details_cls = ItemDetailsV021
                init_flat = self.bind("SteamAPI_InitFlat", I32, PTR)
                ugc = self.bind("SteamAPI_SteamUGC_v021", PTR)
                user = self.bind("SteamAPI_SteamUser_v023", PTR)
                utils = self.bind("SteamAPI_SteamUtils_v010", PTR)
                set_tags_sig = ("UGC", BOOL, U64, ct.POINTER(uwt.StringArray), BOOL)
            elif has_v016:
                self.abi_version = "v016"
                self.details_cls = uwt.ItemDetails
                init_legacy = self.bind("SteamAPI_Init", BOOL)
                ugc = self.bind("SteamAPI_SteamUGC_v016", PTR)
                user = self.bind("SteamAPI_SteamUser_v021", PTR)
                utils = self.bind("SteamAPI_SteamUtils_v010", PTR)
                set_tags_sig = ("UGC", BOOL, U64, ct.POINTER(uwt.StringArray))
            else:
                raise WorkshopError(
                    f"Unsupported Steam DLL ABI in {dll_path}; expected verified v021 or v016 exports."
                )

            signatures = {
                "IsAPICallCompleted": ("Utils", BOOL, U64, ct.POINTER(BOOL)),
                "GetAPICallResult": ("Utils", BOOL, U64, PTR, I32, I32, ct.POINTER(BOOL)),
                "GetAppID": ("Utils", U32),
                "BLoggedOn": ("User", BOOL),
                "GetSteamID": ("User", U64),
                "CreateQueryUGCDetailsRequest": ("UGC", U64, ct.POINTER(U64), U32),
                "SetAllowCachedResponse": ("UGC", BOOL, U64, U32),
                "SendQueryUGCRequest": ("UGC", U64, U64),
                "GetQueryUGCResult": ("UGC", BOOL, U64, U32, ct.POINTER(self.details_cls)),
                "GetQueryUGCNumTags": ("UGC", U32, U64, U32),
                "GetQueryUGCTag": ("UGC", BOOL, U64, U32, U32, PTR, U32),
                "ReleaseQueryUGCRequest": ("UGC", BOOL, U64),
                "StartItemUpdate": ("UGC", U64, U32, U64),
                "SetItemUpdateLanguage": ("UGC", BOOL, U64, ct.c_char_p),
                "SetItemTitle": ("UGC", BOOL, U64, ct.c_char_p),
                "SetItemDescription": ("UGC", BOOL, U64, ct.c_char_p),
                "SetItemVisibility": ("UGC", BOOL, U64, I32),
                "SetItemTags": set_tags_sig,
                "SetItemPreview": ("UGC", BOOL, U64, ct.c_char_p),
                "SetItemContent": ("UGC", BOOL, U64, ct.c_char_p),
                "SubmitItemUpdate": ("UGC", U64, U64, ct.c_char_p),
                "GetItemUpdateProgress": (
                    "UGC",
                    I32,
                    U64,
                    ct.POINTER(U64),
                    ct.POINTER(U64),
                ),
            }
            self.api = {
                name: self.bind(f"SteamAPI_ISteam{family}_{name}", restype, PTR, *args)
                for name, (family, restype, *args) in signatures.items()
            }

            self.saved_env = {key: os.environ.get(key) for key in ("SteamAppId", "SteamGameId")}
            os.environ.update(SteamAppId=str(APP_ID), SteamGameId=str(APP_ID))
            self.temp = tempfile.TemporaryDirectory(prefix="eu5-workshop-mgr-")
            Path(self.temp.name, "steam_appid.txt").write_text(str(APP_ID), encoding="ascii")
            self.saved_cwd = Path.cwd()
            os.chdir(self.temp.name)
            if self.abi_version == "v021":
                err_buf = ct.create_string_buffer(1024)
                rc = int(init_flat(err_buf))
                if rc != 0:
                    detail = err_buf.value.decode("utf-8", errors="replace").strip()
                    raise WorkshopError(
                        f"SteamAPI_InitFlat failed (code={rc}): {detail or 'Start Steam and sign into the owner account.'}"
                    )
            elif not init_legacy():
                raise WorkshopError(
                    "SteamAPI_Init failed. Start Steam, sign into the Workshop item's owner "
                    "account, and run from normal PowerShell outside an isolated sandbox."
                )
            self.initialized = True
            self.ugc, self.utils, self.user = ugc(), utils(), user()
            if not all((self.ugc, self.utils, self.user)):
                raise WorkshopError("Steam returned a null interface handle.")
            if self.api["GetAppID"](self.utils) != APP_ID:
                raise WorkshopError("Steam initialized for a different app; no update started.")
            if not self.api["BLoggedOn"](self.user):
                raise WorkshopError("Steam is offline or not logged in.")
            self.account_id = int(self.api["GetSteamID"](self.user))
            return self
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.initialized:
            self.shutdown()
            self.initialized = False
        if self.saved_cwd is not None:
            os.chdir(self.saved_cwd)
            self.saved_cwd = None
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.saved_env.clear()
        if self.temp is not None:
            self.temp.cleanup()
            self.temp = None
        if self.dll_directory is not None:
            self.dll_directory.close()
            self.dll_directory = None

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def wait(
        self,
        call: int,
        structure: type[ct.Structure],
        callback: int,
        *,
        update_handle: int | None = None,
    ) -> Any:
        """Poll a Steam asynchronous call handle until completion or timeout."""
        if not call:
            raise WorkshopError("Steam returned an invalid asynchronous call handle.")
        deadline = time.monotonic() + self.timeout
        last_progress: tuple[int, int, int] | None = None

        while time.monotonic() < deadline:
            self.run_callbacks()
            failed = BOOL()
            if self.api["IsAPICallCompleted"](self.utils, call, ct.byref(failed)):
                if failed.value:
                    raise WorkshopError("Steam asynchronous request failed (connection or I/O error).")
                result = structure()
                ok = self.api["GetAPICallResult"](
                    self.utils,
                    call,
                    ct.byref(result),
                    ct.sizeof(result),
                    callback,
                    ct.byref(failed),
                )
                if not ok or failed.value:
                    raise WorkshopError("Cannot read Steam callback; no confirmed result.")
                return result

            if update_handle is not None and "GetItemUpdateProgress" in self.api:
                processed, total = U64(), U64()
                status = int(
                    self.api["GetItemUpdateProgress"](
                        self.ugc, update_handle, ct.byref(processed), ct.byref(total)
                    )
                )
                snapshot = (status, int(processed.value), int(total.value))
                if status != 0 and snapshot != last_progress:
                    last_progress = snapshot
                    label = UPDATE_STATUS_NAMES.get(status, f"Status({status})")
                    if total.value:
                        pct = int(100 * processed.value / total.value)
                        print(f"  [Steam] {label}: {pct}% ({processed.value}/{total.value} bytes)", flush=True)
                    else:
                        print(f"  [Steam] {label}...", flush=True)

            time.sleep(0.1)

        raise WorkshopError(f"Steam request timed out after {self.timeout:g} seconds.")

    def query(self, item_id: int) -> dict[str, Any]:
        """Query English/default item details via local SteamUGC (used only as fallback)."""
        ids = (U64 * 1)(item_id)
        handle = self.api["CreateQueryUGCDetailsRequest"](self.ugc, ids, 1)
        if handle in (0, INVALID_HANDLE):
            raise WorkshopError("Cannot create Steam item query.")
        try:
            if not self.api["SetAllowCachedResponse"](self.ugc, handle, 0):
                raise WorkshopError("Cannot disable Steam's query cache.")
            res = self.wait(
                self.api["SendQueryUGCRequest"](self.ugc, handle),
                uwt.QueryCompleted,
                3401,
            )
            uwt.result_ok(res.result, "Query item")
            if res.handle != handle or res.count != 1:
                raise WorkshopError("Query did not return the requested Workshop item.")
            details = self.details_cls()
            if not self.api["GetQueryUGCResult"](self.ugc, handle, 0, ct.byref(details)):
                raise WorkshopError("Cannot read Workshop item details.")
            uwt.result_ok(details.result, "Item details")
            if details.item_id != item_id:
                raise WorkshopError("Steam returned a mismatched item ID.")
            tags: list[str] = []
            for idx in range(self.api["GetQueryUGCNumTags"](self.ugc, handle, 0)):
                buf = ct.create_string_buffer(1024)
                if not self.api["GetQueryUGCTag"](self.ugc, handle, 0, idx, buf, len(buf)):
                    raise WorkshopError("Cannot read the full Workshop tag list.")
                tags.append(buf.value.decode("utf-8", errors="replace"))
            return {
                "item_id": int(details.item_id),
                "source": f"ISteamUGC_{self.abi_version}/GetQueryUGCResult",
                "language": "english",
                "language_id": 0,
                "returned_language_id": 0,
                "title": details.title.decode("utf-8", errors="replace"),
                "description": details.description.decode("utf-8", errors="replace"),
                "utf8_bytes": len(details.description),
                "ugc_limit_bytes": fwi.UGC_DESCRIPTION_MAX_BYTES,
                "exceeds_ugc_8000_byte_limit": len(details.description) > fwi.UGC_DESCRIPTION_MAX_BYTES,
                "consumer_appid": int(details.consumer_app),
                "creator": str(details.owner),
                "visibility": int(details.visibility),
                "hcontent_file": str(details.file_handle),
                "hcontent_preview": str(details.preview_handle),
                "file_size": int(details.file_size),
                "preview_file_size": int(details.preview_size),
                "revision": None,
                "revision_change_number": None,
                "time_updated": int(details.updated),
                "time_updated_utc": None,
                "tags": tags,
                "result": int(details.result),
            }
        finally:
            self.api["ReleaseQueryUGCRequest"](self.ugc, handle)

    def submit_transaction(
        self,
        item_id: int,
        *,
        language: str,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        visibility_id: int | None = None,
        thumbnail: Path | None = None,
        content_dir: Path | None = None,
        change_note: str | None = None,
    ) -> list[str]:
        """Submit a granular Steamworks UGC update calling ONLY specified setters."""
        canonical, _ = fwi.resolve_language(language)
        if (
            title is None
            and description is None
            and tags is None
            and visibility_id is None
            and thumbnail is None
            and content_dir is None
        ):
            raise WorkshopError("Refusing empty Workshop transaction with no fields set.")

        handle = self.api["StartItemUpdate"](self.ugc, APP_ID, item_id)
        if handle in (0, INVALID_HANDLE):
            raise WorkshopError("Steam rejected StartItemUpdate; nothing was submitted.")

        applied_setters: list[str] = []
        if not self.api["SetItemUpdateLanguage"](self.ugc, handle, canonical.encode("ascii")):
            raise WorkshopError(
                f"Steam rejected SetItemUpdateLanguage({canonical!r}); nothing was submitted."
            )
        applied_setters.append(f"SetItemUpdateLanguage({canonical})")

        # Keep ctypes buffers alive until SubmitItemUpdate completes.
        kept_refs: list[Any] = []
        if title is not None:
            if not self.api["SetItemTitle"](self.ugc, handle, title.encode("utf-8")):
                raise WorkshopError("Steam rejected SetItemTitle; nothing was submitted.")
            applied_setters.append("SetItemTitle")

        if description is not None:
            if not self.api["SetItemDescription"](self.ugc, handle, description.encode("utf-8")):
                raise WorkshopError("Steam rejected SetItemDescription; nothing was submitted.")
            applied_setters.append("SetItemDescription")

        if visibility_id is not None:
            if not self.api["SetItemVisibility"](self.ugc, handle, int(visibility_id)):
                raise WorkshopError("Steam rejected SetItemVisibility; nothing was submitted.")
            applied_setters.append(f"SetItemVisibility({visibility_id})")

        if tags is not None:
            encoded = (ct.c_char_p * len(tags))(*(tag.encode("utf-8") for tag in tags))
            values = uwt.StringArray(encoded, len(tags))
            kept_refs.extend((encoded, values))
            if getattr(self, "abi_version", "v016") == "v021":
                tags_ok = self.api["SetItemTags"](self.ugc, handle, ct.byref(values), False)
            else:
                tags_ok = self.api["SetItemTags"](self.ugc, handle, ct.byref(values))
            if not tags_ok:
                raise WorkshopError("Steam rejected SetItemTags; nothing was submitted.")
            applied_setters.append("SetItemTags")

        if thumbnail is not None:
            resolved_thumb = str(thumbnail.resolve())
            if not self.api["SetItemPreview"](self.ugc, handle, resolved_thumb.encode("utf-8")):
                raise WorkshopError("Steam rejected SetItemPreview; nothing was submitted.")
            applied_setters.append("SetItemPreview")

        if content_dir is not None:
            resolved_dir = str(content_dir.resolve())
            if not self.api["SetItemContent"](self.ugc, handle, resolved_dir.encode("utf-8")):
                raise WorkshopError("Steam rejected SetItemContent; nothing was submitted.")
            applied_setters.append("SetItemContent")

        note_arg = change_note.encode("utf-8") if change_note else None
        call = self.api["SubmitItemUpdate"](self.ugc, handle, note_arg)
        try:
            res = self.wait(call, uwt.UpdateCompleted, 3404, update_handle=handle)
        except KNOWN_ERRORS as exc:
            raise WorkshopError(
                f"{exc} Submission outcome is unknown; run 'status' or 'diff' before retrying --apply."
            ) from None

        uwt.result_ok(res.result, f"Submit update ({canonical})")
        if res.needs_agreement:
            raise WorkshopError(
                "Steam requires the Workshop legal agreement. Accept it in Steam, then check 'status'."
            )
        if res.item_id != item_id:
            raise WorkshopError(
                "Submission returned an unexpected item ID; inspect the Workshop page before retrying."
            )
        return applied_setters


# ---------------------------------------------------------------------------
# Remote fetching & diff helpers
# ---------------------------------------------------------------------------


def fetch_languages(
    item_id: int,
    languages: list[str],
    *,
    timeout: float = 30.0,
    api_key: str | None = None,
    opener: Callable[..., Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Fetch remote item details for each requested canonical language."""
    records: dict[str, dict[str, Any]] = {}
    for lang in languages:
        canonical, _ = fwi.resolve_language(lang)
        if canonical in records:
            continue
        records[canonical] = fwi.fetch_item_details(
            item_id,
            language=canonical,
            timeout=timeout,
            api_key=api_key,
            opener=opener,
        )
    return records


def compute_diff_report(
    *,
    item_id: int,
    remote: Mapping[str, Mapping[str, Any]],
    spec: Mapping[str, Any],
    keep_crlf: bool = False,
) -> dict[str, Any]:
    """Compare validated local spec fields against fetched remote Workshop details."""
    baseline = remote.get("english") or next(iter(remote.values()), None)
    desc_diffs: dict[str, dict[str, Any]] = {}
    title_diffs: dict[str, dict[str, Any]] = {}
    has_changes = False

    for lang, local_desc_info in spec["descriptions"].items():
        remote_entry = remote[lang]
        raw_remote = str(remote_entry.get("description", ""))
        remote_cmp = raw_remote if keep_crlf else normalize_newlines(raw_remote)
        local_cmp = local_desc_info["text"]
        lang_id = remote_entry.get("language_id")
        returned_id = remote_entry.get("returned_language_id")
        missing_loc = returned_id is not None and lang_id is not None and returned_id != lang_id
        changed = missing_loc or (remote_cmp != local_cmp)
        eol_only = (not missing_loc) and (normalize_newlines(raw_remote) == normalize_newlines(local_cmp)) and (raw_remote != local_cmp)
        if changed:
            has_changes = True
        diff_lines = list(
            difflib.unified_diff(
                remote_cmp.splitlines(),
                local_cmp.splitlines(),
                fromfile=f"remote/{lang}",
                tofile=f"local/{lang}",
                lineterm="",
                n=2,
            )
        )
        desc_diffs[lang] = {
            "changed": changed,
            "missing_localization_fallback": missing_loc,
            "eol_only": eol_only,
            "remote_bytes": len(remote_cmp.encode("utf-8")),
            "local_bytes": local_desc_info["utf8_bytes"],
            "limit_bytes": DESCRIPTION_MAX_UTF8_BYTES,
            "diff_lines": diff_lines,
        }

    for lang, local_title_info in spec["titles"].items():
        remote_entry = remote[lang]
        lang_id = remote_entry.get("language_id")
        returned_id = remote_entry.get("returned_language_id")
        missing_loc = returned_id is not None and lang_id is not None and returned_id != lang_id
        remote_title = str(remote_entry.get("title", ""))
        changed = missing_loc or (remote_title != local_title_info["text"])
        if changed:
            has_changes = True
        title_diffs[lang] = {
            "changed": changed,
            "missing_localization_fallback": missing_loc,
            "remote": remote_title,
            "local": local_title_info["text"],
        }

    tag_diff: dict[str, Any] | None = None
    if spec["tags"] is not None and baseline is not None:
        remote_tags = list(baseline.get("tags", []))
        local_tags = list(spec["tags"])
        changed = set(remote_tags) != set(local_tags)
        if changed:
            has_changes = True
        tag_diff = {
            "changed": changed,
            "remote": remote_tags,
            "local": local_tags,
            "add": [t for t in local_tags if t not in remote_tags],
            "remove": [t for t in remote_tags if t not in local_tags],
        }

    vis_diff: dict[str, Any] | None = None
    if spec["visibility_id"] is not None and baseline is not None:
        remote_vis = baseline.get("visibility")
        local_vis = spec["visibility_id"]
        changed = remote_vis != local_vis
        if changed:
            has_changes = True
        vis_diff = {
            "changed": changed,
            "remote_id": remote_vis,
            "remote": VISIBILITY_NAMES.get(remote_vis, str(remote_vis)),
            "local_id": local_vis,
            "local": spec["visibility"],
        }

    return {
        "item_id": item_id,
        "has_changes": has_changes,
        "descriptions": desc_diffs,
        "titles": title_diffs,
        "tags": tag_diff,
        "visibility": vis_diff,
    }


def plan_transactions(
    *,
    spec: Mapping[str, Any],
    diff_report: Mapping[str, Any] | None = None,
    before_records: Mapping[str, Mapping[str, Any]] | None = None,
    keep_crlf: bool = False,
    force: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Build ordered minimal SteamUGC transaction plan and list skipped no-op languages."""
    touched_langs = sorted(
        set(spec["descriptions"]) | set(spec["titles"]),
        key=lambda lang: (0 if lang == "english" else 1, lang),
    )

    active_langs: list[str] = []
    skipped_langs: list[str] = []
    for lang in touched_langs:
        if force or diff_report is None:
            active_langs.append(lang)
            continue
        desc_changed = lang in diff_report["descriptions"] and diff_report["descriptions"][lang]["changed"]
        title_changed = lang in diff_report["titles"] and diff_report["titles"][lang]["changed"]
        if desc_changed or title_changed:
            active_langs.append(lang)
        else:
            skipped_langs.append(lang)

    has_global = (
        (spec["tags"] is not None and (force or diff_report is None or (diff_report["tags"] and diff_report["tags"]["changed"])))
        or (spec["visibility_id"] is not None and (force or diff_report is None or (diff_report["visibility"] and diff_report["visibility"]["changed"])))
        or spec["thumbnail"] is not None
        or spec["content_dir"] is not None
    )

    transactions: list[dict[str, Any]] = []
    if not active_langs and has_global:
        active_langs = ["english"]

    for idx, lang in enumerate(active_langs):
        is_first = idx == 0
        preserved_fields: list[str] = []
        desc_entry = spec["descriptions"].get(lang)
        title_entry = spec["titles"].get(lang)

        if lang == "english":
            if not force and diff_report is not None:
                if lang in diff_report["descriptions"] and not diff_report["descriptions"][lang]["changed"]:
                    desc_entry = None
                if lang in diff_report["titles"] and not diff_report["titles"][lang]["changed"]:
                    title_entry = None
            title_val = title_entry["text"] if title_entry is not None else None
            desc_val = desc_entry["text"] if desc_entry is not None else None
        else:
            # Steamworks overwrites the full (title, description) pair when submitting
            # non-English localizations; preserve the remote sibling field automatically.
            if title_entry is not None:
                title_val = title_entry["text"]
            elif before_records is not None and lang in before_records:
                b_rec = before_records[lang]
                if b_rec.get("returned_language_id") == b_rec.get("language_id") and b_rec.get("title"):
                    title_val = str(b_rec["title"])
                    preserved_fields.append("title")
                else:
                    title_val = None
            else:
                title_val = None

            if desc_entry is not None:
                desc_val = desc_entry["text"]
            elif before_records is not None and lang in before_records:
                b_rec = before_records[lang]
                if b_rec.get("returned_language_id") == b_rec.get("language_id") and b_rec.get("description"):
                    raw_desc = str(b_rec["description"])
                    desc_val = raw_desc if keep_crlf else normalize_newlines(raw_desc)
                    if len(desc_val.encode("utf-8")) > DESCRIPTION_MAX_UTF8_BYTES:
                        raise WorkshopError(
                            f"[{lang}] Existing remote description exceeds {DESCRIPTION_MAX_UTF8_BYTES} "
                            "UTF-8 bytes; cannot auto-preserve during title-only update."
                        )
                    preserved_fields.append("description")
                else:
                    desc_val = None
            else:
                desc_val = None

        tx = {
            "language": lang,
            "title": title_val,
            "description": desc_val,
            "preserved_fields": preserved_fields,
            "tags": spec["tags"] if (is_first and (force or diff_report is None or (diff_report["tags"] and diff_report["tags"]["changed"]))) else None,
            "visibility_id": spec["visibility_id"] if (is_first and (force or diff_report is None or (diff_report["visibility"] and diff_report["visibility"]["changed"]))) else None,
            "thumbnail": Path(spec["thumbnail"]["path"]) if (is_first and spec["thumbnail"] is not None) else None,
            "content_dir": Path(spec["content_dir"]["path"]) if (is_first and spec["content_dir"] is not None) else None,
            "change_note": spec["change_note"]["text"] if (is_first and spec["change_note"] is not None) else None,
        }
        if any(
            tx[field] is not None
            for field in ("title", "description", "tags", "visibility_id", "thumbnail", "content_dir")
        ):
            transactions.append(tx)

    return transactions, skipped_langs


# ---------------------------------------------------------------------------
# Subcommand handlers
# ---------------------------------------------------------------------------


def _definitions_path(game_dir: Path | None) -> Path:
    if game_dir is not None:
        return uwt.find_game(game_dir) / "game/main_menu/create_mod_tags.json"
    return BASE_ROOT / "reference_game_files/game/main_menu/create_mod_tags.json"


def _spec_from_args(args: argparse.Namespace) -> dict[str, Any]:
    descriptions = parse_lang_paths(getattr(args, "desc", None), flag="--desc")
    titles = parse_lang_texts(getattr(args, "title", None), flag="--title")
    change_note = load_change_note(
        getattr(args, "change_note", None),
        getattr(args, "change_note_file", None),
        keep_crlf=getattr(args, "keep_crlf", False),
    )
    game_dir = getattr(args, "game_dir", None)
    definitions = _definitions_path(game_dir)
    return validate_spec(
        descriptions=descriptions,
        titles=titles,
        metadata_path=getattr(args, "metadata", None),
        tags_csv=getattr(args, "tags", None),
        thumbnail_path=getattr(args, "thumbnail", None),
        visibility=getattr(args, "visibility", None),
        content_dir=getattr(args, "content", None),
        change_note=change_note,
        definitions=definitions,
        keep_crlf=getattr(args, "keep_crlf", False),
        strict_bbcode=getattr(args, "strict_bbcode", False),
    )


def _ensure_any_update_field(spec: Mapping[str, Any]) -> None:
    if not any(
        (
            spec["descriptions"],
            spec["titles"],
            spec["tags"] is not None,
            spec["visibility_id"] is not None,
            spec["thumbnail"] is not None,
            spec["content_dir"] is not None,
        )
    ):
        raise WorkshopError(
            "Specify at least one update field: --desc, --title, --metadata, --tags, "
            "--thumbnail, --visibility, or --content."
        )


def handle_validate(args: argparse.Namespace) -> int:
    """Handle `validate` subcommand (100% offline)."""
    spec = _spec_from_args(args)
    if not any(
        (
            spec["descriptions"],
            spec["titles"],
            spec["tags"] is not None,
            spec["visibility_id"] is not None,
            spec["thumbnail"] is not None,
            spec["content_dir"] is not None,
            spec["change_note"] is not None,
            spec["errors"],
        )
    ):
        raise WorkshopError(
            "Nothing to validate. Pass at least one of --desc, --title, --metadata, "
            "--tags, --thumbnail, --visibility, --content, or --change-note."
        )
    if args.json:
        printable = {k: v for k, v in spec.items()}
        for rec in printable["descriptions"].values():
            rec.pop("text", None)
        print(json.dumps(printable, ensure_ascii=False, indent=2))
        return 0 if spec["ok"] else 1

    print("Validation mode: offline")
    for lang, info in spec["descriptions"].items():
        print(
            f"  [DESC {lang}] {info['utf8_bytes']} / {info['limit_bytes']} bytes "
            f"({info['remaining_bytes']} remaining) <- {info['path']}"
        )
    for lang, info in spec["titles"].items():
        print(
            f"  [TITLE {lang}] {info['utf8_bytes']} / {info['limit_bytes']} bytes: {info['text']}"
        )
    if spec["tags"] is not None:
        print(f"  [TAGS] {', '.join(spec['tags'])}")
    if spec["visibility"] is not None:
        print(f"  [VISIBILITY] {spec['visibility']} ({spec['visibility_id']})")
    if spec["thumbnail"] is not None:
        print(
            f"  [THUMBNAIL] {spec['thumbnail']['bytes']} / {spec['thumbnail']['limit_bytes']} "
            f"bytes <- {spec['thumbnail']['path']}"
        )
    if spec["content_dir"] is not None:
        c = spec["content_dir"]
        print(f"  [CONTENT] {c['mod_name']} v{c['version']} <- {c['path']}")
    if spec["change_note"] is not None:
        n = spec["change_note"]
        print(f"  [CHANGE NOTE] {n['utf8_bytes']} / {n['limit_bytes']} bytes")

    for warn in spec["warnings"]:
        print(f"WARN: {warn}")
    for err in spec["errors"]:
        print(f"ERROR: {err}", file=sys.stderr)
    if spec["ok"]:
        print("[OK] All offline Workshop checks passed.")
        return 0
    return 1


def handle_status(
    args: argparse.Namespace,
    *,
    client_factory: Callable[[Path, float], Any] | None = None,
    opener: Callable[..., Any] | None = None,
) -> int:
    """Handle `status` subcommand (read-only Web API + optional Steam ownership check)."""
    timeout = validate_timeout(args.timeout)
    langs = parse_lang_list(args.lang)
    records = fetch_languages(args.item_id, langs, timeout=timeout, opener=opener)
    baseline = records.get("english") or next(iter(records.values()))

    owner_status: str | None = None
    owns_item: bool | None = None
    if args.check_owner:
        factory = WorkshopSteamClient if client_factory is None else client_factory
        dll_path = resolve_steam_dll(getattr(args, "steam_dll", None), args.game_dir)
        with factory(dll_path, timeout) as client:
            creator = baseline.get("creator")
            owns_item = creator is not None and str(client.account_id) == str(creator)
            owner_status = "yes" if owns_item else "no"

    payload = {
        "item_id": args.item_id,
        "consumer_appid": baseline.get("consumer_appid"),
        "creator": baseline.get("creator"),
        "visibility": VISIBILITY_NAMES.get(baseline.get("visibility"), baseline.get("visibility")),
        "visibility_id": baseline.get("visibility"),
        "tags": baseline.get("tags", []),
        "hcontent_file": baseline.get("hcontent_file"),
        "hcontent_preview": baseline.get("hcontent_preview"),
        "file_size": baseline.get("file_size"),
        "preview_file_size": baseline.get("preview_file_size"),
        "revision": baseline.get("revision"),
        "time_updated_utc": baseline.get("time_updated_utc"),
        "owns_item": owns_item,
        "languages": {
            lang: {
                "title": rec["title"],
                "utf8_bytes": rec["utf8_bytes"],
                "limit_bytes": DESCRIPTION_MAX_UTF8_BYTES,
                "language_id": rec["language_id"],
                "returned_language_id": rec["returned_language_id"],
                "source": rec["source"],
            }
            for lang, rec in records.items()
        },
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"Item: https://steamcommunity.com/sharedfiles/filedetails/?id={args.item_id}")
    print(f"App ID: {payload['consumer_appid']} | Visibility: {payload['visibility']} | Revision: {payload['revision']}")
    print(f"Tags: {', '.join(payload['tags']) or '(none)'}")
    print(f"Updated (UTC): {payload['time_updated_utc'] or 'unknown'}")
    print(f"Content handle: {payload['hcontent_file']} ({payload['file_size']} bytes) | Preview handle: {payload['hcontent_preview']}")
    if owner_status is not None:
        print(f"Logged-in Steam account owns item: {owner_status}")
    for lang, info in payload["languages"].items():
        note = ""
        if info["returned_language_id"] != info["language_id"]:
            note = f" [NOTE: returned id={info['returned_language_id']}, localization missing/fallback]"
        print(
            f"  [{lang}] {info['utf8_bytes']} / {DESCRIPTION_MAX_UTF8_BYTES} bytes | "
            f"Title: {info['title']}{note}"
        )
    return 0


def handle_pull(
    args: argparse.Namespace,
    *,
    opener: Callable[..., Any] | None = None,
) -> int:
    """Handle `pull` subcommand (download raw UTF-8 BBCode descriptions without BOM)."""
    timeout = validate_timeout(args.timeout)
    explicit_outs = parse_lang_paths(args.desc_out, flag="--desc-out")
    requested_langs = parse_lang_list(args.lang) if args.lang is not None or not explicit_outs else []
    langs = list(dict.fromkeys([*explicit_outs.keys(), *requested_langs]))
    if not explicit_outs and args.out_dir is None:
        raise WorkshopError("Specify --desc-out LANG=PATH or --out-dir DIR.")

    records = fetch_languages(args.item_id, langs, timeout=timeout, opener=opener)
    saved: dict[str, str] = {}
    for lang in langs:
        rec = records[lang]
        out_path = explicit_outs.get(lang)
        if out_path is None:
            assert args.out_dir is not None
            out_path = args.out_dir / f"{lang}.bbcode"
        text = rec["description"] if args.keep_crlf else normalize_newlines(rec["description"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8", newline="\n")
        saved[lang] = str(out_path)
        fallback_note = ""
        if rec["returned_language_id"] != rec["language_id"]:
            fallback_note = (
                f" [WARN: returned language_id={rec['returned_language_id']}, "
                f"requested {rec['language_id']}]"
            )
        print(f"[PULLED {lang}] {len(text.encode('utf-8'))} bytes -> {out_path}{fallback_note}")

    if args.manifest_out is not None:
        manifest = {
            "item_id": args.item_id,
            "languages": {
                lang: {
                    "path": saved[lang],
                    "title": records[lang]["title"],
                    "utf8_bytes": records[lang]["utf8_bytes"],
                    "returned_language_id": records[lang]["returned_language_id"],
                }
                for lang in langs
            },
        }
        args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
        args.manifest_out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[MANIFEST] {args.manifest_out}")
    return 0


def _print_diff_report(report: Mapping[str, Any]) -> None:
    print(f"Diff for item {report['item_id']}:")
    for lang, info in report["descriptions"].items():
        status = "MISSING_REMOTE_LOC" if info["missing_localization_fallback"] else ("CHANGED" if info["changed"] else "UNCHANGED")
        eol = " (line endings normalized)" if info["eol_only"] else ""
        print(
            f"  [DESC {lang}] {status}{eol} "
            f"(remote={info['remote_bytes']} -> local={info['local_bytes']} / {info['limit_bytes']} bytes)"
        )
        for line in info["diff_lines"]:
            print(f"    {line}")
    for lang, info in report["titles"].items():
        status = "MISSING_REMOTE_LOC" if info["missing_localization_fallback"] else ("CHANGED" if info["changed"] else "UNCHANGED")
        print(f"  [TITLE {lang}] {status}: {info['remote']!r} -> {info['local']!r}")
    if report["tags"] is not None:
        t = report["tags"]
        status = "CHANGED" if t["changed"] else "UNCHANGED"
        print(f"  [TAGS] {status} | add={t['add'] or '[]'} remove={t['remove'] or '[]'}")
    if report["visibility"] is not None:
        v = report["visibility"]
        status = "CHANGED" if v["changed"] else "UNCHANGED"
        print(f"  [VISIBILITY] {status}: {v['remote']} -> {v['local']}")


def handle_diff(
    args: argparse.Namespace,
    *,
    opener: Callable[..., Any] | None = None,
) -> int:
    """Handle `diff` subcommand (read-only remote vs local unified diff)."""
    timeout = validate_timeout(args.timeout)
    spec = _spec_from_args(args)
    if not spec["ok"]:
        for err in spec["errors"]:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    target_langs = list(dict.fromkeys(["english", *spec["descriptions"].keys(), *spec["titles"].keys()]))
    records = fetch_languages(args.item_id, target_langs, timeout=timeout, opener=opener)
    report = compute_diff_report(
        item_id=args.item_id,
        remote=records,
        spec=spec,
        keep_crlf=args.keep_crlf,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for warn in spec["warnings"]:
            print(f"WARN: {warn}")
        _print_diff_report(report)
    if args.exit_code and report["has_changes"]:
        return 1
    return 0


def _readback_verify(
    *,
    item_id: int,
    transactions: list[dict[str, Any]],
    before: Mapping[str, Mapping[str, Any]],
    spec: Mapping[str, Any],
    api_key: str | None,
    timeout: float,
    keep_crlf: bool,
    opener: Callable[..., Any] | None,
    retries: int,
    delay: float,
    client: Any,
) -> None:
    updated_langs = [tx["language"] for tx in transactions]
    check_langs = list(dict.fromkeys(["english", *updated_langs]))
    expected_desc = {tx["language"]: tx["description"] for tx in transactions if tx["description"] is not None}
    expected_title = {tx["language"]: tx["title"] for tx in transactions if tx["title"] is not None}
    expected_tags = next((tx["tags"] for tx in transactions if tx["tags"] is not None), None)
    expected_vis = next((tx["visibility_id"] for tx in transactions if tx["visibility_id"] is not None), None)
    thumb_changed = any(tx["thumbnail"] is not None for tx in transactions)
    content_changed = any(tx["content_dir"] is not None for tx in transactions)

    if any(lang != "english" for lang in updated_langs) and not api_key:
        raise WorkshopError(
            "Update submitted, but verifying non-English localizations requires STEAM_WEB_API_KEY "
            "(or pass --skip-readback to acknowledge)."
        )

    last_mismatch = "Readback did not run."
    for attempt in range(retries):
        try:
            if api_key or all(lang == "english" for lang in check_langs):
                after = fetch_languages(
                    item_id,
                    check_langs,
                    timeout=timeout,
                    api_key=api_key if api_key is not None else "",
                    opener=opener,
                )
            else:
                after = {"english": client.query(item_id)}
        except KNOWN_ERRORS as exc:
            last_mismatch = f"Readback failed: {exc}"
        else:
            mismatches: list[str] = []
            for lang, exp in expected_desc.items():
                rec = after[lang]
                actual_desc = rec["description"] if keep_crlf else normalize_newlines(rec["description"])
                if rec.get("returned_language_id") != rec.get("language_id"):
                    mismatches.append(
                        f"[{lang}] returned language_id={rec.get('returned_language_id')} (expected {rec.get('language_id')})"
                    )
                elif actual_desc != exp:
                    mismatches.append(f"[{lang}] remote description differs from submitted text")
            for lang, exp in expected_title.items():
                rec = after[lang]
                if rec.get("returned_language_id") != rec.get("language_id"):
                    mismatches.append(f"[{lang}] title localization id mismatch")
                elif rec.get("title") != exp:
                    mismatches.append(f"[{lang}] remote title {rec.get('title')!r} != {exp!r}")

            base_before = before["english"]
            base_after = after["english"]
            if expected_tags is not None:
                if set(base_after.get("tags", [])) != set(expected_tags):
                    mismatches.append(f"tags readback {base_after.get('tags')!r} != {expected_tags!r}")
            elif set(base_after.get("tags", [])) != set(base_before.get("tags", [])):
                mismatches.append("protected tags changed unexpectedly")

            if expected_vis is not None:
                if base_after.get("visibility") != expected_vis:
                    mismatches.append(f"visibility {base_after.get('visibility')} != {expected_vis}")
            elif (
                base_before.get("visibility") is not None
                and base_after.get("visibility") is not None
                and base_after.get("visibility") != base_before.get("visibility")
            ):
                mismatches.append("protected visibility changed unexpectedly")

            if (
                not content_changed
                and base_before.get("hcontent_file")
                and base_after.get("hcontent_file")
                and base_after["hcontent_file"] != base_before["hcontent_file"]
            ):
                mismatches.append("protected hcontent_file handle changed unexpectedly")

            if (
                not thumb_changed
                and base_before.get("hcontent_preview")
                and base_after.get("hcontent_preview")
                and base_after["hcontent_preview"] != base_before["hcontent_preview"]
            ):
                mismatches.append("protected hcontent_preview handle changed unexpectedly")

            for lang in updated_langs:
                if lang not in expected_title and lang in before:
                    b_rec, a_rec = before[lang], after[lang]
                    if b_rec.get("returned_language_id") == b_rec.get("language_id") and a_rec.get("title") != b_rec.get("title"):
                        mismatches.append(f"[{lang}] untouched title changed unexpectedly")
                if lang not in expected_desc and lang in before:
                    b_rec, a_rec = before[lang], after[lang]
                    if b_rec.get("returned_language_id") == b_rec.get("language_id"):
                        b_d = b_rec["description"] if keep_crlf else normalize_newlines(b_rec["description"])
                        a_d = a_rec["description"] if keep_crlf else normalize_newlines(a_rec["description"])
                        if a_d != b_d:
                            mismatches.append(f"[{lang}] untouched description changed unexpectedly")

            if not mismatches:
                return
            last_mismatch = "; ".join(mismatches)

        if attempt + 1 < retries and delay > 0:
            time.sleep(delay)

    raise WorkshopError(
        f"Update accepted, but readback verification did not converge ({last_mismatch}). "
        "Wait briefly and run 'status' or 'diff'; do not blindly retry --apply."
    )


def handle_update(
    args: argparse.Namespace,
    *,
    client_factory: Callable[[Path, float], Any] | None = None,
    opener: Callable[..., Any] | None = None,
    api_key_override: str | None = None,
    readback_retries: int = 3,
    readback_delay: float = 1.5,
) -> int:
    """Handle `update` subcommand: offline preview (default), `--check`, or `--apply`."""
    factory = WorkshopSteamClient if client_factory is None else client_factory
    timeout = validate_timeout(args.timeout)
    spec = _spec_from_args(args)
    _ensure_any_update_field(spec)
    for warn in spec["warnings"]:
        print(f"WARN: {warn}")
    if not spec["ok"]:
        for err in spec["errors"]:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    online = bool(args.check or args.apply)
    if not online:
        transactions, _ = plan_transactions(spec=spec, diff_report=None, force=args.force)
        print(f"Item: https://steamcommunity.com/sharedfiles/filedetails/?id={args.item_id}")
        print(f"Offline preview only ({len(transactions)} Steamworks transaction(s) planned):")
        for idx, tx in enumerate(transactions, 1):
            fields = [
                name
                for name, val in (
                    ("title", tx["title"]),
                    ("description", tx["description"]),
                    ("tags", tx["tags"]),
                    ("visibility", tx["visibility_id"]),
                    ("thumbnail", tx["thumbnail"]),
                    ("content", tx["content_dir"]),
                )
                if val is not None
            ]
            untouched = [
                name
                for name, val in (
                    ("title", tx["title"]),
                    ("description", tx["description"]),
                    ("tags", tx["tags"]),
                    ("visibility", tx["visibility_id"]),
                    ("thumbnail", tx["thumbnail"]),
                    ("content", tx["content_dir"]),
                )
                if val is None
            ]
            print(
                f"  {idx}. [{tx['language']}] call: {', '.join(fields)} "
                f"| untouched: {', '.join(untouched) or 'none'}"
            )
            if tx["language"] != "english" and ((tx["title"] is None) != (tx["description"] is None)):
                print(
                    "      note: --apply auto-preserves existing remote localized sibling field "
                    "(title/description) via Web API"
                )
        print("Re-run with --check to diff against Steam or --apply to submit.")
        return 0

    resolved_key = fwi.read_api_key() if api_key_override is None else (api_key_override.strip() or None)
    touched_langs = list(dict.fromkeys(["english", *spec["descriptions"].keys(), *spec["titles"].keys()]))
    non_english_touched = [lang for lang in touched_langs if lang != "english"]
    if non_english_touched and not resolved_key:
        if args.check or not getattr(args, "skip_readback", False):
            raise WorkshopError(
                f"Inspecting/updating localized entries ({', '.join(non_english_touched)}) requires "
                f"{fwi.API_KEY_ENV_VAR} in env or Windows HKCU\\Environment."
            )
        partial_langs = [
            lang
            for lang in non_english_touched
            if lang not in spec["titles"] or lang not in spec["descriptions"]
        ]
        if partial_langs:
            raise WorkshopError(
                f"Refusing partial non-English update ({', '.join(partial_langs)}) with --skip-readback "
                f"when {fwi.API_KEY_ENV_VAR} is unset: Steamworks clears any omitted localized sibling "
                "field (title/description), so pass both --title LANG=... and --desc LANG=... or configure the API key."
            )

    before_records: dict[str, dict[str, Any]] | None = None
    if resolved_key or not non_english_touched:
        before_records = fetch_languages(
            args.item_id,
            touched_langs if resolved_key else ["english"],
            timeout=timeout,
            api_key=resolved_key if resolved_key is not None else "",
            opener=opener,
        )
        baseline = before_records["english"]
        if baseline.get("consumer_appid") not in (None, APP_ID):
            raise WorkshopError(
                f"Item belongs to app {baseline.get('consumer_appid')}, not EU5 ({APP_ID})."
            )
        diff_report = compute_diff_report(
            item_id=args.item_id,
            remote=before_records,
            spec=spec,
            keep_crlf=args.keep_crlf,
        )
        _print_diff_report(diff_report)
    else:
        diff_report = None

    if args.check:
        if not args.skip_steam_check:
            dll_path = resolve_steam_dll(getattr(args, "steam_dll", None), args.game_dir)
            with factory(dll_path, timeout) as client:
                creator = before_records["english"].get("creator") if before_records else None
                if creator is None:
                    creator = client.query(args.item_id).get("creator")
                owns = creator is not None and str(client.account_id) == str(creator)
                print("Logged-in Steam account owns item:", "yes" if owns else "no")
        print("Read-only check complete. No changes submitted.")
        return 0

    # --apply path
    transactions, skipped_langs = plan_transactions(
        spec=spec,
        diff_report=diff_report,
        before_records=before_records,
        keep_crlf=args.keep_crlf,
        force=args.force,
    )
    if skipped_langs:
        print(f"Skipping unchanged localization(s): {', '.join(skipped_langs)}")
    if not transactions:
        print("Already up to date; no Workshop submission needed.")
        return 0

    dll_path = resolve_steam_dll(getattr(args, "steam_dll", None), args.game_dir)
    print("Steam DLL:", dll_path, flush=True)
    with factory(dll_path, timeout) as client:
        if before_records is None:
            q = client.query(args.item_id)
            before_records = {"english": q}
        baseline = before_records["english"]
        if baseline.get("consumer_appid") not in (None, APP_ID):
            raise WorkshopError(
                f"Refusing update: item belongs to app {baseline.get('consumer_appid')}, not EU5 ({APP_ID})."
            )
        creator = baseline.get("creator")
        if creator is None:
            creator = client.query(args.item_id).get("creator")
        if creator is None or str(client.account_id) != str(creator):
            raise WorkshopError(
                "Refusing update: signed-in Steam account does not own this Workshop item."
            )

        for idx, tx in enumerate(transactions, 1):
            preserved_note = (
                f" (auto-preserved remote {', '.join(tx['preserved_fields'])})"
                if tx.get("preserved_fields")
                else ""
            )
            print(f"Submitting transaction {idx}/{len(transactions)} [{tx['language']}]{preserved_note}...", flush=True)
            setters = client.submit_transaction(
                args.item_id,
                language=tx["language"],
                title=tx["title"],
                description=tx["description"],
                tags=tx["tags"],
                visibility_id=tx["visibility_id"],
                thumbnail=tx["thumbnail"],
                content_dir=tx["content_dir"],
                change_note=tx["change_note"],
            )
            print(f"  [Accepted] {', '.join(setters)}", flush=True)

        if args.skip_readback:
            print("Update submitted (--skip-readback set; skipped remote readback verification).")
            return 0

        print("Verifying remote Workshop state...", flush=True)
        _readback_verify(
            item_id=args.item_id,
            transactions=transactions,
            before=before_records,
            spec=spec,
            api_key=resolved_key,
            timeout=timeout,
            keep_crlf=args.keep_crlf,
            opener=opener,
            retries=readback_retries,
            delay=readback_delay,
            client=client,
        )
        print("Verified: updated fields match remote state and untouched handles/fields are preserved.")
        return 0


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def _add_spec_args(parser: argparse.ArgumentParser, *, allow_uploads: bool) -> None:
    parser.add_argument(
        "--desc",
        action="append",
        default=[],
        metavar="LANG=PATH",
        help="Localized description file (repeatable, e.g. --desc en=en.txt --desc zh=zh.txt).",
    )
    parser.add_argument(
        "--title",
        action="append",
        default=[],
        metavar="LANG=TEXT",
        help="Localized Workshop title (repeatable, e.g. --title zh=\"我的模组\").",
    )
    parser.add_argument("--metadata", type=Path, default=None, help="EU5 metadata.json for tags.")
    parser.add_argument("--tags", default=None, help="Comma-separated EU5 SteamRef tags.")
    parser.add_argument(
        "--visibility",
        choices=list(VISIBILITY_MAP),
        default=None,
        help="Workshop visibility (public, friends, private, unlisted).",
    )
    parser.add_argument("--game-dir", type=Path, default=None, help="EU5 install root.")
    parser.add_argument("--keep-crlf", action="store_true", help="Do not normalize CRLF to LF.")
    parser.add_argument(
        "--strict-bbcode",
        action="store_true",
        help="Treat unbalanced BBCode tags as validation errors instead of warnings.",
    )
    if allow_uploads:
        parser.add_argument("--thumbnail", type=Path, default=None, help="Preview image (<= 1 MiB).")
        parser.add_argument("--content", type=Path, default=None, help="Built mod content directory.")
        parser.add_argument("--change-note", default=None, help="Inline update changelog text.")
        parser.add_argument("--change-note-file", type=Path, default=None, help="Changelog text file.")


def build_parser() -> argparse.ArgumentParser:
    """Create the multi-command CLI parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Complete EU5 Steam Workshop manager (offline validation, Web API read/diff/pull, "
            "and granular Steamworks DLL updates without re-uploading untouched fields)."
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Offline validation of descriptions, BBCode, tags, images.")
    p_val.add_argument("--item-id", type=fwi.item_number, default=None, help="Optional Workshop ID label.")
    _add_spec_args(p_val, allow_uploads=True)
    p_val.add_argument("--json", action="store_true", help="Emit validation result as JSON.")

    p_status = sub.add_parser("status", help="Inspect remote Workshop metadata and per-language byte counts.")
    p_status.add_argument("--item-id", required=True, type=fwi.item_number)
    p_status.add_argument("--lang", default=None, help="Comma-separated languages (default: english[,schinese]).")
    p_status.add_argument("--check-owner", action="store_true", help="Check Steam ownership via local DLL.")
    p_status.add_argument("--steam-dll", type=Path, default=None, help="Explicit steam_api64.dll path.")
    p_status.add_argument("--game-dir", type=Path, default=None)
    p_status.add_argument("--timeout", type=float, default=30.0)
    p_status.add_argument("--json", action="store_true")

    p_pull = sub.add_parser("pull", help="Download raw UTF-8 BBCode descriptions from Steam.")
    p_pull.add_argument("--item-id", required=True, type=fwi.item_number)
    p_pull.add_argument("--desc-out", action="append", default=[], metavar="LANG=PATH")
    p_pull.add_argument("--out-dir", type=Path, default=None)
    p_pull.add_argument("--lang", default=None, help="Comma-separated languages to pull.")
    p_pull.add_argument("--manifest-out", type=Path, default=None)
    p_pull.add_argument("--keep-crlf", action="store_true")
    p_pull.add_argument("--timeout", type=float, default=30.0)

    p_diff = sub.add_parser("diff", help="Diff local descriptions/title/tags/visibility against Steam.")
    p_diff.add_argument("--item-id", required=True, type=fwi.item_number)
    _add_spec_args(p_diff, allow_uploads=False)
    p_diff.add_argument("--exit-code", action="store_true", help="Exit 1 when differences exist.")
    p_diff.add_argument("--timeout", type=float, default=30.0)
    p_diff.add_argument("--json", action="store_true")

    p_upd = sub.add_parser(
        "update",
        help="Granularly update only specified fields (description-only, tags-only, combined, etc.).",
    )
    p_upd.add_argument("--item-id", required=True, type=fwi.item_number)
    _add_spec_args(p_upd, allow_uploads=True)
    p_upd.add_argument("--steam-dll", type=Path, default=None, help="Explicit steam_api64.dll path.")
    p_upd.add_argument("--force", action="store_true", help="Submit even if local text matches remote.")
    p_upd.add_argument(
        "--skip-steam-check",
        action="store_true",
        help="With --check, skip local Steam client ownership probe.",
    )
    p_upd.add_argument(
        "--skip-readback",
        action="store_true",
        help="After --apply, skip Web API readback verification.",
    )
    p_upd.add_argument("--timeout", type=float, default=60.0)
    modes = p_upd.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Read remote diff + ownership without writing.")
    modes.add_argument("--apply", action="store_true", help="Submit specified changes to Steam and verify.")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return handle_validate(args)
        if args.command == "status":
            return handle_status(args)
        if args.command == "pull":
            return handle_pull(args)
        if args.command == "diff":
            return handle_diff(args)
        if args.command == "update":
            return handle_update(args)
        raise WorkshopError(f"Unsupported command: {args.command}")
    except KNOWN_ERRORS as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(
            "Interrupted. If submission had started, check 'status' or 'diff' before retrying.",
            file=sys.stderr,
        )
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
