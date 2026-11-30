# Secrets, Credentials & Steam Web API Safety

## Non-negotiable red lines — never leak credentials

Credentials (including `STEAM_WEB_API_KEY`, API tokens, session cookies, and passwords) must stay strictly outside chat transcripts, source code, config files, test fixtures, scratch outputs, and git history.

1. **Never ask the user to paste secrets**: Instruct the user to set local OS environment variables (for example, Windows User environment variable `STEAM_WEB_API_KEY` in `HKCU\Environment`). Never store secrets in `.env`, `.workshop/*.json`, `metadata.json`, scripts, or Markdown docs.
2. **Forbidden shell, PowerShell, CMD, Registry, and Python commands**:
   - **PowerShell / CMD**: NEVER run `$env:STEAM_WEB_API_KEY`, `Get-ChildItem Env:`, `dir env:`, `set`, `[Environment]::GetEnvironmentVariable('STEAM_WEB_API_KEY', ...)`, or `reg query HKCU\Environment`.
   - **POSIX shells**: NEVER run `env`, `printenv`, or `echo "$STEAM_WEB_API_KEY"`.
   - **Python**: NEVER print `os.environ`, `os.getenv(...)`, `winreg.QueryValueEx(...)`, slices/prefixes/suffixes, lengths, hashes, or `repr()` of a real secret.
3. **Forbidden HTTP, URL, and CLI vectors**:
   - Never add or accept `--key` or `--api-key` CLI flags (command-line argv leaks into shell history, transcripts, and process lists).
   - Never run `curl -v`, `Invoke-WebRequest -Verbose`, print `request.full_url`, or write ad-hoc `?key=...` one-liners when shared tooling exists.
   - Never let `urllib.error.HTTPError`, `URLError`, or traceback frames expose `url` / `filename` / `reason` containing `key=...`.

---

## Safe boolean-only presence check

When verifying whether the user's machine has `STEAM_WEB_API_KEY` configured (in process env or Windows `HKCU\Environment`), print **only a boolean** (`True` / `False`):

```powershell
$env:PYTHONUTF8 = '1'
& $env:EU5_PYTHON -c "import sys; sys.path.insert(0, '.eu5-base/scripts'); from fetch_workshop_item import read_api_key; print('configured:', bool(read_api_key()))"
```

---

## Implementation & exception redaction checklist

Every script that reads `STEAM_WEB_API_KEY` or another local credential must enforce all four safeguards:

1. **In-memory lookup (`read_api_key`)**: Check `os.environ` first; on Windows when unset, fall back to `winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment')` (`QueryValueEx`) strictly in memory so IDE shells do not require a restart after `[Environment]::SetEnvironmentVariable(..., 'User')`.
2. **URL & secret scrubbing (`redact_secret`)**: Redact both `([?&]key=)[^&\s"']+` regex matches and literal + URL-encoded (`quote` / `quote_plus`) copies of the secret across all error strings and logs.
3. **Traceback isolation (`from None`)**: Wrap `urllib.error.HTTPError`, `URLError`, `OSError`, `TimeoutError`, `ValueError`, and `json.JSONDecodeError` in a clean domain error (`ToolError`) and re-raise **`from None`**. Because `HTTPError` stores the full URL with `?key=...` in `.url` / `.filename`, chaining exceptions (`from exc`) risks dumping the key in tracebacks or debugger locals.
4. **Offline unit tests**: Test HTTP/URL error redaction, env-vs-registry priority, and response parsing with synthetic dummy tokens (e.g., `"dummy-key"`, `"SECRET_KEY_ABC+123"`) and mocked openers (`opener=None` default so `mock.patch` on `urllib.request.urlopen` works offline).

---

## Shared Workshop tools

- **Full granular Workshop manager (`validate` / `status` / `pull` / `diff` / `update`)**: Use `.eu5-base/scripts/workshop_manager.py` (or workspace launcher `scripts/workshop_manager.py` with `--target` / `sync-desc` / `sync-tags`). Reads `STEAM_WEB_API_KEY` via `fetch_workshop_item.read_api_key()` for multilingual checks/diffs/readback and uses EU5's local `binaries/steam_api64.dll` (`ISteamUGC_v016`) to submit **only** specified fields (such as localized descriptions without re-uploading content files). See `.eu5-base/docs/guides/Workshop_Manager.md`.
- **Read metadata & localized BBCode descriptions**: Use `.eu5-base/scripts/fetch_workshop_item.py` (or a workspace thin launcher such as `scripts/fetch_workshop_item.py --target ...`). Reads `STEAM_WEB_API_KEY` automatically for multilingual `IPublishedFileService/GetDetails/v1/` (integer `ELanguage` IDs `0..29`) and falls back to unauthenticated `ISteamRemoteStorage/GetPublishedFileDetails/v1/` for English only. See `.eu5-base/docs/guides/Workshop_Item_Fetch.md`.
- **Synchronize Workshop tags**: Use `.eu5-base/scripts/update_workshop_tags.py` (Steamworks DLL `ISteamUGC`; does not use a Steam Web API key). See `.eu5-base/docs/guides/Workshop_Tags.md`.
