# Shared EU5 agent requirements

Read `.eu5-base/CLAUDE.md` before acting. Then read the current workspace `CLAUDE.md` and `AGENTS.md` (if present). Shared rules and workspace rules are cumulative: the workspace may add constraints but must not hide the base reference corpus or workflow.

When working from the `eu5-modding-base` checkout itself, treat `.eu5-base/`
references as paths relative to the base root and read `CLAUDE.md`,
`AGENTS.md`, and `docs/knowledge/BRIEF.md` directly.

The workspace must provide `.eu5-base`; if it is absent, run `scripts/bootstrap_base.py`. Use the workspace context builder to load both roots. Do not infer that a local BRIEF or route table contains the complete knowledge set.

**Secrets & credentials (MANDATORY):** Never ask the user to paste API keys, tokens, or passwords, and NEVER print, echo, slice, inspect, or dump user credentials (such as `STEAM_WEB_API_KEY`) from process environment variables (`$env:*`, `Env:`, `os.environ`) or the Windows Registry (`HKCU\Environment`), nor pass secrets on CLI command lines or in unredacted URLs/tracebacks. Follow `.eu5-base/CLAUDE.md` (`## Secrets & API keys (NON-NEGOTIABLE)`) and `.eu5-base/docs/knowledge/risk_cards/secrets_and_workshop_api.md`.

**Windows `.eu5-base` symlink / worktree removal (MANDATORY):** On Windows, `.eu5-base` MUST be a directory symlink (`mklink /D`, requires Developer Mode) — NEVER an NTFS junction (`mklink /J`), because `git worktree remove --force` (even Git 2.49.0.windows.1) traverses NTFS junctions recursively and wipes `eu5-modding-base`! Before running `git worktree remove` or `Remove-Item -Recurse` on any worktree that might still contain a legacy junction, verify `(Get-Item <wt>\.eu5-base).LinkType` and disconnect any `Junction` first with `cmd /c rmdir "<wt>\.eu5-base"` (never recursive delete). Also ensure `.gitignore` / `.git/info/exclude` uses `/.eu5-base` (without trailing slash) so Git ignores directory symlinks cleanly.

**Live EU5 game-launch verification policy (MANDATORY):** By default, do **NOT** launch `eu5.exe` / Europa Universalis V for live in-game verification; the user performs in-game verification themselves. Rely on `.eu5-base` references, static validators, offline tests, and GUI renderers. **Sole exception:** if the user explicitly requests strong/full automated execution of a task (e.g., “强自动化执行任务”), the agent **should** launch `eu5.exe` to perform live verification (using an isolated `-userdir` under a disposable workspace temp folder so the user's real Paradox Documents directory, `playsets.json`, and `game/mod/` stay untouched).
