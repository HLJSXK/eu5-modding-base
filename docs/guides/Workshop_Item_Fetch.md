# 只读拉取 Steam Workshop 条目信息与原始 BBCode 描述

`scripts/fetch_workshop_item.py` 是所有 EU5 模组工作区共用的只读 Steam Workshop 查询工具。它按语言获取条目标题、标签、时间戳、**原始未渲染 BBCode 描述**，并检查 UTF-8 字节数是否超过 Steamworks UGC 描述上限（`8000` 字节）。

## 何时需要 `STEAM_WEB_API_KEY`

- **英文（默认/`english`）**：若本地未配置 Key，自动回退调用免密钥接口 `ISteamRemoteStorage/GetPublishedFileDetails/v1/`。
- **中文及其他本地化语言（`zh` / `schinese` / `zh-tw` / `koreana` 等）**：Steam 公开免密钥接口只返回默认英文描述；多语言版本必须调用认证接口 `IPublishedFileService/GetDetails/v1/`，且必须传入 Steamworks 整型 `ELanguage` 枚举值（例如简体中文 `6`，传入字符串 `"schinese"` 会被服务端静默回退为 `0` 英文）。工具已内置完整的 `0..29` 映射及常见别名（`en`、`zh`、`zh-cn`、`zh_cn`、`simp_chinese`、`zh-tw`、`zh_tw`、`korean`）。

## 用户一次性本地配置（Windows）

在普通终端执行（将 `<你的Key>` 替换为从 Steam Web API Key 页面申请的值；不要把真实 Key 发给 AI 或写入任何仓库文件）：

```powershell
[Environment]::SetEnvironmentVariable('STEAM_WEB_API_KEY', '<你的Key>', 'User')
```

`fetch_workshop_item.py` 的 `read_api_key()` 会优先检查当前进程环境变量 `os.environ`，当当前终端或 IDE 尚未继承新环境变量时，在 Windows 下会自动在内存中读取注册表 `HKCU\Environment`——因此**设置完 User 环境变量后无需重启 IDE 即可直接使用**。

## AI 代理严格保密协议（不可违反）

详细条款见 `.eu5-base/CLAUDE.md`（`## Secrets & API keys (NON-NEGOTIABLE)`）与 `.eu5-base/docs/knowledge/risk_cards/secrets_and_workshop_api.md`：

- **禁止索要或落盘**：绝不让用户在对话中输入密钥，绝不写入 `.env`、`.workshop/*.json`、源码、测试夹具或 Git 记录。
- **禁止打印或整表导出**：绝不运行或打印 `$env:STEAM_WEB_API_KEY`、`Get-ChildItem Env:`、`dir env:`、`set`、`env`、`printenv`、`reg query HKCU\Environment`、`print(os.environ)`、`winreg.QueryValueEx(...)` 返回值，以及密钥的任何前缀、切片或长度；排查是否就绪时仅允许输出布尔值（`bool(read_api_key())`）。
- **禁止命令行传参与裸请求**：禁止使用 `--key` / `--api-key` CLI 参数、禁止 `curl -v`、禁止手写带 `?key=...` 的临时单行命令。
- **错误与栈回溯全量脱敏**：工具通过 `redact_secret()` 清除原始/URL 编码密钥及 `([?&]key=)[^&\s"']+`，并以 `raise ToolError(...) from None` 切断异常链，防止 `HTTPError.url` 泄露密钥。

## 使用方法

先设置 `$env:EU5_PYTHON` 为本机 `eu5` 环境中 64 位 `python.exe` 的绝对路径：

```powershell
$env:PYTHONUTF8 = '1'

# 在 eu5-modding-base 中直接按 --item-id 查询（简体中文）并保存到文件（无 BOM UTF-8）
& $env:EU5_PYTHON scripts/fetch_workshop_item.py --item-id 3698931463 --lang zh --out sol_zh.bbcode

# 在已接入 .eu5-base 的模组工作区通过薄启动器查询（例如默认目标 sol 或指定 --target sol-pp）
& $env:EU5_PYTHON scripts/fetch_workshop_item.py --lang zh --out sol_zh.bbcode
& $env:EU5_PYTHON scripts/fetch_workshop_item.py --target sol-pp --lang en --json
& $env:EU5_PYTHON scripts/fetch_workshop_item.py --item-id 3698931463 --lang zh --description-only
```

- `--out` 会以无 BOM UTF-8（`encoding="utf-8"`, `newline="\n"`）保存原始 BBCode。
- 若描述 UTF-8 字节数超过 `8000`（Steamworks `k_cchPublishedDocumentDescriptionMax` 上限），摘要与 `stderr` 会发出超限警告，JSON 结果中的 `exceeds_ugc_8000_byte_limit` 为 `true`。

## 离线回归测试

所有测试均使用合成假密钥并在完全离线环境下运行：

```powershell
$env:PYTHONUTF8 = '1'
# 在 eu5-modding-base 仓库中：
& $env:EU5_PYTHON scripts/test_fetch_workshop_item.py
# 在模组工作区中（会串联执行 .eu5-base 共享套件 + 工作区启动器测试）：
& $env:EU5_PYTHON scripts/test_fetch_workshop_item.py
```
