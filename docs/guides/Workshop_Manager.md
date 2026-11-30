# Steam Workshop 全功能管理工具 (`workshop_manager.py`)

`scripts/workshop_manager.py` 是所有接入 `.eu5-base` 的 EU5 模组工作区共用的完整 Steam Workshop 管理引擎。它将 **Steam Web API 只读/多语言校验链路** 与 **EU5 本地 `steam_api64.dll` 细粒度写入链路** 组合为统一 CLI，可在**不重传 Mod 本体文件、不动封面或标签**的前提下独立修改单个或多个语言的描述/标题，也支持按需组合更新标签、可见性、封面与内容目录。

## 能力总览

| 子命令 | 联网需求 | 核心作用 |
|---|---|---|
| `validate` | 纯离线 | 检查描述 UTF-8 字节数（`<= 7999`，含 CRLF→LF 规范化提示）、NUL 字节、BBCode 成对闭合、`title <= 128` 字节、EU5 官方标签有效性、封面图体积（`<= 1 MiB`）及内容目录 `.metadata/metadata.json` |
| `status` | Web API（只读；`--check-owner` 需本地 Steam） | 查看远端 `consumer_appid`、可见性、revision、标签、内容/封面句柄与各语言标题/描述字节占用（识别缺失翻译时的英文回退） |
| `pull` | Web API（只读） | 拉取指定语言原始未渲染 BBCode，以无 BOM UTF-8 保存到本地文件 |
| `diff` | Web API（只读） | 对比本地描述/标题/标签/可见性与线上状态，规范化 CRLF/LF 后输出 unified diff 与字节差（支持 `--exit-code` 用于检查脚本） |
| `update` | 默认纯离线预览；`--check` 只读检查；`--apply` 写入 + 读回验证 | 仅调用用户显式指定字段对应的 `ISteamUGC` setter，未传字段绝不覆盖 |

## 工作机制与 Steamworks 限制

1. **为什么能“只改描述、不传文件”**
   - Steamworks `ISteamUGC` 采用事务式增量更新：调用 `StartItemUpdate(3450310, item_id)` 后，`workshop_manager.py` **仅**对明确传入的字段调用 `SetItemUpdateLanguage`、`SetItemDescription`（及可选 `SetItemTitle` / `SetItemTags` / `SetItemVisibility` / `SetItemPreview` / `SetItemContent`），未指定的全局字段（Mod 本体、封面、标签、可见性）完全不调用任何 setter，直接 `SubmitItemUpdate`。
   - **非英文多语言 `(title, description)` 成对覆写特性（已实测确认）**：英文（`english`）句柄上的 `SetItemTitle` 与 `SetItemDescription` 互相独立；但任何**非英文语言**（例如 `schinese`）句柄在 `SubmitItemUpdate` 时会整体覆写该语言的 `(title, description)` 二元组——只传描述会清空该语言标题，只传标题会清空该语言描述。为此，`workshop_manager.py` 在 `--apply` 规划非英文事务时，会自动从线上 `GetDetails/v1` 状态读取当前已存在的同语言对侧字段（仅当 `returned_language_id == language_id`，不会误用英文回退标题）并一并提交；若未配置 `STEAM_WEB_API_KEY` 且尝试在 `--skip-readback` 下仅改单侧字段，工具会直接拒绝提交。
   - 同时修改多种语言（例如英文 + 简体中文）时，工具会在每个语言句柄之间按顺序提交独立事务；全局字段（`tags` / `visibility` / `thumbnail` / `content` / `change_note`）只在**第一个实际提交的事务**上附带一次，避免重复提交。
   - 提交前若发现某个语言的内容与线上一致（且非语言回退），默认自动跳过，除非传入 `--force`。
2. **已核对的 Steamworks SDK 1.53 硬限制**
   - `k_cchPublishedDocumentDescriptionMax = 8000` C 字符串缓冲：含末尾 `\0`，安全上限为 **`7999` UTF-8 字节**（`>= 7500` 字节时自动预警；将 `\r\n` 规范为 `\n` 可避免无意义的字节浪费）。
   - `k_cchPublishedDocumentTitleMax = 129`：安全上限为 **`128` UTF-8 字节**，单行无换行。
   - Preview 封面图：`.png` / `.jpg` / `.jpeg` / `.gif`，最大 **`1048576` 字节（1 MiB）**。
3. **写前与写后安全护栏（`--apply`）**
   - `STEAM_WEB_API_KEY`（用于非英文多语言校验与读回）：按 `.eu5-base/CLAUDE.md` 与 `docs/knowledge/risk_cards/secrets_and_workshop_api.md` 保密协议严格在内存中从环境变量 / Windows `HKCU\Environment` 读取，异常全量脱敏且用 `from None` 截断回溯链。
   - 验证 `consumer_appid == 3450310` 且**当前登录 Steam 账号 `GetSteamID() == creator`**，非原作者直接拒绝提交。
   - 提交完成后自动读回验证：核对改动的描述/标题/标签/可见性已在远端生效，并确认未触碰的 `hcontent_file`、`hcontent_preview`、标签、可见性及其他字段句柄未发生意外变动。
   - `SteamAPI_Init` 需在本机登录原作者账号的 Steam 客户端运行环境（普通 PowerShell，与 Steam 同权限等级）下执行。

## 通用调用示例（直接在 `eu5-modding-base` 运行）

```powershell
$env:PYTHONUTF8 = '1'

# 1. 离线检查中英文描述长度、BBCode 与标签
& $env:EU5_PYTHON scripts/workshop_manager.py validate `
  --desc en=desc_en.txt --desc zh=desc_zh.txt --metadata src/my_mod/.metadata/metadata.json

# 2. 只读查看线上多语言状态
& $env:EU5_PYTHON scripts/workshop_manager.py status --item-id 1234567890 --lang en,zh

# 3. 对比本地文件与线上差异
& $env:EU5_PYTHON scripts/workshop_manager.py diff --item-id 1234567890 --desc zh=desc_zh.txt

# 4. 仅更新简体中文描述：先离线预览 -> 再 --check 检查 -> 确认后 --apply
& $env:EU5_PYTHON scripts/workshop_manager.py update --item-id 1234567890 --desc zh=desc_zh.txt
& $env:EU5_PYTHON scripts/workshop_manager.py update --item-id 1234567890 --desc zh=desc_zh.txt --check
& $env:EU5_PYTHON scripts/workshop_manager.py update --item-id 1234567890 --desc zh=desc_zh.txt --apply

# 5. 离线回归测试
& $env:EU5_PYTHON scripts/test_workshop_manager.py
```
