"""Build a self-contained offline review site from EU5 events or design drafts."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if __package__:
    from .event_review_site.draft_loader import load_drafts
    from .event_review_site.model import finish, load, validate_profile
    from .event_review_site.script_loader import load_scripts
else:
    from event_review_site.draft_loader import load_drafts
    from event_review_site.model import finish, load, validate_profile
    from event_review_site.script_loader import load_scripts

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "event_review_site/templates"
PREFIX = "window.EU5_EVENT_REVIEW_DATA = "


def launcher_bytes(index, launcher):
    try:
        target = os.path.relpath(index, launcher.parent)
        prefix = "%~dp0"
    except ValueError:  # Different Windows drives.
        target = str(index.resolve())
        prefix = ""
    target = target.replace("/", "\\").replace("%", "%%")
    return ('@echo off\r\nsetlocal disabledelayedexpansion\r\nchcp 65001 >nul\r\n'
            f'start "" "{prefix}{target}"\r\n').encode("utf-8")


def bundle(args):
    profile = load(args.profile) if args.profile else {}
    validate_profile(profile)
    if args.draft:
        if args.events or args.namespace or args.match or args.all:
            raise ValueError("Script selectors require --mod-root")
        data, defaults = load_drafts(args.draft)
    else:
        data, defaults = load_scripts(args, profile)
    finish(data, args, defaults, profile)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    files = {args.out / "data.js": (PREFIX + payload + ";\n").encode()}
    if not args.json_only:
        for name in ("index.html", "style.css", "app.js", "ornament.svg"):
            files[args.out / name] = (TEMPLATES / name).read_text(encoding="utf-8").encode()
    if args.launcher:
        if args.json_only or args.launcher.suffix.lower() != ".cmd":
            raise ValueError("--launcher needs a .cmd path and a full site")
        files[args.launcher] = launcher_bytes(args.out / "index.html", args.launcher)
    stale = []
    for path, content in files.items():
        if path.is_file() and path.read_bytes() == content:
            continue
        if args.check:
            stale.append(str(path))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    if stale:
        raise ValueError("Out of date: " + ", ".join(stale))
    print(f"{len(data['events'])} events, {len(data['definitions'])} definitions, {len(data['issues'])} warnings")
    print((args.out / ("data.js" if args.json_only else "index.html")).resolve().as_uri())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mod-root", type=Path, help="Workspace, src, or mod directory")
    mode.add_argument("--draft", type=Path, action="append", help="YAML/JSON draft (repeatable)")
    parser.add_argument("--events", action="append", default=[], help="Event path or glob (repeatable)")
    parser.add_argument("--namespace", action="append", help="Allowed namespace (repeatable)")
    parser.add_argument("--match", help="Case-insensitive regex on filename, namespace or ID")
    parser.add_argument("--all", action="store_true", help="Start with all event files")
    parser.add_argument("--workspace-root", type=Path)
    parser.add_argument("--base-ref", type=Path, default=HERE.parent / "reference_game_files/game")
    parser.add_argument("--profile", type=Path, help="YAML/JSON display and vocabulary rules")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--site-id")
    parser.add_argument("--title")
    parser.add_argument("--title-en")
    parser.add_argument("--subtitle")
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--check", action="store_true", help="Fail if any requested output differs")
    parser.add_argument("--json-only", action="store_true", help="Write or check data.js alone")
    try:
        bundle(parser.parse_args())
    except (OSError, ValueError, KeyError, TypeError, re.error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
