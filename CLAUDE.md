# EU5 Modding Base — Shared Agent Instructions

This file is the shared workflow contract for EU5 workspaces mounted through `.eu5-base`.

When this repository itself is the current workspace, read the paths in this
file relative to the repository root: `.eu5-base/` means `.`. When a mod
workspace mounts this repository, use its `.eu5-base/` junction as written.

## Startup

1. Read this file.
2. Read the workspace root `CLAUDE.md` and any workspace `AGENTS.md`.
3. Read `.eu5-base/docs/knowledge/BRIEF.md`, then the workspace `docs/knowledge/BRIEF.md`.
4. For GUI work, read `.eu5-base/docs/guides/EU5_GUI_Modding_Guide.md` and the workspace GUI supplement, if present.
5. For gameplay design, read `.eu5-base/docs/knowledge/EU5_Gameplay_Reference.md`; keep workspace-specific application notes separate.
6. Before a non-trivial edit, run the workspace context builder. It must merge base routes/cards/rules with local routes/cards/rules.
   The shared workflow contract is `docs/guides/AI_Tool_Workflow_Prompt.md`.

If `.eu5-base` is missing, stop and run the workspace `scripts/bootstrap_base.py` (or follow its printed repair command), then restart the startup sequence. Never silently continue with only local knowledge.

## Live EU5 Verification Policy (MANDATORY)

- **Default: do NOT launch EU5.** Never start `eu5.exe` / the Europa Universalis V game client for live in-game verification by default — the user performs in-game verification themselves. Use `.eu5-base` references, static validators (`scripts/validate.py`), offline unit/regression tests, and the offline GUI renderer instead.
- **Exception (explicit strong-automation request):** If and only if the user explicitly asks for strong/full automated task execution (e.g., “强自动化执行任务”), the agent **should** launch `eu5.exe` to run live verification. When doing so, always isolate the run via `-userdir` inside a disposable workspace `tmp/` directory and never mutate the user's real Paradox Documents folder, `playsets.json`, or Steam `game/mod/` test directories.

## Generic action registration

Before adding, renaming, moving or generating a generic action, complete its
AI-list `actions` entry, root-owned message type and all five localized suffixes:
`HEADER/TITLE/SETUP/LOG/MAP`. Follow the `generic_action_registration` alert from
`scripts/ai_context.py`; it is required and is never part of the truncated rule list.
Use `docs/knowledge/risk_cards/generic_actions.md` for the worked contract.

## EU5 reference policy

EU5 uses Jomini; do not assume EU4 syntax. For uncertain syntax, consult `.eu5-base/reference_official_defines/`, then `.eu5-base/reference_game_files/`, then `.eu5-base/reference_mods/`. The checked-in source corpus is evidence, not a license to guess. Mandatory-reference categories include block overrides, custom tooltips, GUI templates and expressions, location ranks, modifiers, undeclared scripted triggers/effects, variable maps, localization encoding, and GUI icons.

The current location-rank enum is `rural_settlement`, `town`, `city`, `megalopolis`; verify the corpus when the game version changes. Localization YAML requires UTF-8 BOM and straight ASCII double quotes. Preserve features while fixing syntax; do not remove behavior merely because an expression failed.

## Knowledge ownership

Base files describe reusable engine behavior, reference evidence, and tooling contracts. Workspace files describe that project's source, generated outputs, design decisions, and implementation-specific rules. When a shared rule is discovered, update the base rule and its provenance; when it only depends on a project's solver, wonder, IO, victory, or GUI implementation, keep it local. Do not copy one project's strategy into another project's startup context.

After changing shared knowledge or workflow files, regenerate `.eu5-base/docs/knowledge/BRIEF.md` and run the base and workspace knowledge tests. Keep `docs/knowledge/MIGRATION_COVERAGE.yaml` complete when moving entries.

## Secrets & API keys (NON-NEGOTIABLE)

Follow these rules across every EU5 workspace and when working inside `.eu5-base` directly. Follow the untruncated `secret_non_exposure_protocol` alert from `scripts/ai_context.py` and read `.eu5-base/docs/knowledge/risk_cards/secrets_and_workshop_api.md` before touching Workshop tools or API-key callers.

1. **Zero chat, file, or git storage**: Never ask the user to paste API keys, tokens, passwords, or cookies into chat, prompts, `.env` files, `.workshop/*.json`, `metadata.json`, source files, test fixtures, scratch files, artifacts, or commit messages. Credentials stay strictly in the user's local OS environment (e.g., Windows User environment variable `STEAM_WEB_API_KEY` in `HKCU\Environment`).
2. **Forbidden shell, registry, and Python inspection commands (zero-character exposure)**:
   - NEVER execute or print `$env:STEAM_WEB_API_KEY`, `Get-ChildItem Env:`, `dir env:`, `set`, `env`, `printenv`, `reg query HKCU\Environment`, echoed `[Environment]::GetEnvironmentVariable(...)`, `print(os.environ)`, printed `winreg.QueryValueEx(...)` results, or any prefix, suffix, slice, character count, or `repr()` of a secret value.
   - If you must verify whether a credential is configured, emit **only a boolean** (`configured: True` / `False`) from an in-memory check.
3. **No CLI secret flags, verbose HTTP dumps, or ad-hoc URL scripts**:
   - Never add or pass `--key` or `--api-key` CLI flags (command-line arguments appear in transcripts, shell history, and process tables).
   - Never run `curl -v`, `Invoke-WebRequest -Verbose`, print `request.full_url`, or write ad-hoc inline `curl` / `urllib` one-liners containing `?key=...` when `.eu5-base/scripts/fetch_workshop_item.py` covers the operation.
4. **Mandatory script & exception redaction contract**:
   - Credential-consuming scripts read `STEAM_WEB_API_KEY` in-memory via `read_api_key()` (`os.environ` first, Windows `HKCU\Environment` fallback when unset).
   - Scrub both literal/URL-encoded secrets and `(?i)([?&]key=)[^&\s"']+` (`redact_secret()`) across all `HTTPError`, `URLError`, `OSError`, `ValueError`, and JSON decode failures, and re-raise with `from None` so Python tracebacks never leak `HTTPError.url` or chained exception attributes.
   - Unit tests must stay 100% offline with synthetic dummy tokens (e.g. `"dummy-key"`) and assert that failure paths redact secrets completely.
