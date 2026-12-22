#!/usr/bin/env python3
"""Generate the shared EU5 knowledge brief."""
from datetime import date
from pathlib import Path
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import yaml
ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "docs" / "knowledge"
def main():
    rules = yaml.safe_load((KNOWLEDGE / "anti_patterns.yaml").read_text(encoding="utf-8")) or []
    enums = yaml.safe_load((KNOWLEDGE / "valid_enums.yaml").read_text(encoding="utf-8")) or {}
    lines = ["# EU5 Shared Knowledge Brief", "", "> Generated from this base checkout. Do not edit directly.", f"> Last updated: {date.today()}", "", "## Startup", "", "- Read this base's `CLAUDE.md` plus the project workspace's `CLAUDE.md`.", "- Read this brief and the workspace's own `docs/knowledge/BRIEF.md`.", "- Consult `.eu5-base/reference_official_defines/`, `.eu5-base/reference_game_files/`, and the workspace-appropriate community snapshot.", "- For GUI work, read `.eu5-base/docs/guides/EU5_GUI_Modding_Guide.md`; the renderer accepts explicit workspace and game paths.", "", "## Live EU5 Verification Policy (MANDATORY)", "", "- **Default:** Do NOT launch `eu5.exe` / EU5 for live in-game verification; the user performs in-game verification themselves.", "- **Exception:** Only when the user explicitly requests strong/full automated execution (e.g., “强自动化执行任务”), the agent **should** launch `eu5.exe` for live verification using an isolated `-userdir` inside a disposable workspace `tmp/` directory.", "", "## Secrets & credentials (MANDATORY)", "", "- NEVER ask for, print, echo, slice, or dump `STEAM_WEB_API_KEY`, `$env:*`, `Env:`, `os.environ`, or `HKCU\\Environment` (emit at most a boolean when checking readiness).", "- Never pass `--key` / `--api-key` CLI flags or run `curl -v` / ad-hoc `?key=` commands; scrub raw/URL-encoded secrets + `key=` params and re-raise errors with `from None`. Read `.eu5-base/docs/knowledge/risk_cards/secrets_and_workshop_api.md`.", "", "## Shared resources", "", "- `reference_game_files/`: one filtered 1.4 text mirror; source snapshots/logs are recorded in `migration/`.", "- `reference_official_defines/`: official type and script definitions.", "- `reference_mods/`: shared community reference collection; installed Workshop refresh provenance is recorded in `migration/`.", "- `vanilla_error_filters.txt`: additive union of both vanilla log baselines; exact sources and rule origins are under `migration/`.", "", "## Shared enums", "", "| Enum | Values | Source |", "| --- | --- | --- |"]
    for key, item in enums.items():
        lines.append(f"| `{key}` | {', '.join(item.get('values', []))} | {item.get('source', '')} |")
    lines.extend(["", "## Shared tools", "",
                  "- `scripts/export_event_review_site.py`: build an offline catalogue from EU5 scripts or YAML/JSON design drafts and collect Markdown feedback. See `docs/guides/Event_Review_Site.md` and `scripts/test_event_review_site.py`.",
                  "- `scripts/workshop_manager.py`: full Steam Workshop manager (`validate`, `status`, `pull`, `diff`, `update`) combining Web API multilingual inspection/readback with granular `steam_api64.dll` updates (description-only, title-only, tags-only, thumbnail, visibility, content) and `7999`-byte / BBCode checks. See `docs/guides/Workshop_Manager.md` and `docs/knowledge/risk_cards/secrets_and_workshop_api.md`.",
                  "- `scripts/test_workshop_manager.py`: offline regressions for payload validation, BBCode checks, CRLF/LF diffing, `--check`/`--apply` guards, per-setter DLL isolation, and secret redaction.",
                  "- `scripts/fetch_workshop_item.py`: read-only Steam Workshop item fetcher (raw BBCode `file_description`, title, tags, UTF-8 byte count vs 8000-byte UGC limit); supports `--lang` via `STEAM_WEB_API_KEY` (`IPublishedFileService/GetDetails/v1`, process env then Windows `HKCU\\Environment`) with unauthenticated English fallback and secret redaction. See `docs/guides/Workshop_Item_Fetch.md` and `docs/knowledge/risk_cards/secrets_and_workshop_api.md`.",
                  "- `scripts/test_fetch_workshop_item.py`: offline regressions for language mapping, API key lookup, secret redaction in HTTP/URL errors, `--out`/`--json`/`--description-only` output, and English fallback.",
                  "- `scripts/update_workshop_tags.py`: synchronize an existing EU5 Workshop item's tags from explicit `--metadata` and `--item-id`; offline preview by default, `--check` reads Steam, `--apply` submits tags and verifies the result. See `docs/guides/Workshop_Tags.md`.",
                  "- `scripts/test_update_workshop_tags.py`: offline regressions for input validation, tag-only submission, callback handling and shared-path resolution."])
    lines.extend(["", "## Shared anti-patterns", "", f"The shared registry contains **{len(rules)}** reusable rules. Load the workspace registry cumulatively; do not shadow a shared ID.", "", "| ID | Category | Scope |", "| --- | --- | --- |"])
    for item in rules:
        lines.append(f"| `{item.get('id', '')}` | {item.get('category', '')} | {item.get('scope', '')} |")
    (KNOWLEDGE / "BRIEF.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[OK] generated {KNOWLEDGE / 'BRIEF.md'} ({len(rules)} rules, {len(enums)} enums)")
if __name__ == "__main__": main()
