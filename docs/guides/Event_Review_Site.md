# EU5 event review workbench

Use the same offline catalogue to present a proposal before scripting and to audit implemented events with their real localization, call chains and effects. The exporter needs Python 3.11 and PyYAML. Opening the generated site needs only a browser with JavaScript enabled.

## Build from a mounted workspace

Run in the mod workspace. In the base checkout omit the `.eu5-base/` prefix.

```powershell
$env:PYTHONUTF8 = '1'
$env:EU5_PYTHON = 'C:\Users\Hades\anaconda3\envs\eu5\python.exe'
$tool = '.eu5-base/scripts/export_event_review_site.py'

# Implemented events
& $env:EU5_PYTHON $tool --mod-root . --namespace al_guild --out tmp/event_review/guild --site-id guild

# Proposal saved from the example below
& $env:EU5_PYTHON $tool --draft guild.yaml --out tmp/event_review/guild-plan --site-id guild-plan
```

- Choose one input mode. Repeat `--draft` to append YAML, YML or JSON files in order. IDs must be unique. Categories and facet values merge by ID. Later files override matching definition and concept keys and other metadata fields.
- `--mod-root` accepts a mod with `in_game/events`, a workspace or its `src`. Discovery prefers a direct mod, then `src/stable`, then a unique child mod. Specify the exact mod for other layouts. `--workspace-root` controls relative source paths. `--base-ref` defaults to the mounted base's `reference_game_files/game`.
- By default all event files are included. Repeat `--events 'sub/*.txt'` to union paths or globs. Search roots include the mod, its events folder, the workspace and the current directory. `--all` includes the entire events tree too. Repeat `--namespace` for alternative namespaces. `--match '^al_guild\.1$'` filters filename, namespace or ID case-insensitively. File, namespace and regex constraints intersect. Other files can still supply dispatches.
- `--out` is required. `--title`, `--title-en`, `--subtitle` and `--site-id` override metadata. Keep a stable ASCII slug (letters, digits, hyphens and underscores) across revisions. Without one, the exporter derives an ID from the mod/workspace name or draft title/filename, hashing non-ASCII names when needed.
- Add `--launcher OpenGuild.cmd` for a Windows shortcut. Repeat the same command with `--check` to detect missing or stale outputs without writing. `--json-only` writes or checks only the JavaScript data assignment. Omit it for a browsable site.

## Draft example

Save this as `guild.yaml`. For a minimal proposal, only `events` and a string `id` per entry are required.

```yaml
meta:
  title: {zh: 行会的抉择, en: The Guild's Choice}
  design_notes: 比较两条路线的财政代价。
  facets:
    - id: stage
      label: {zh: 阶段, en: Stage}
      values: [{id: prep, zh: 筹备, en: Prep, color: '#d79468'}]
definitions:
  charter: {kind: modifier, name: 行会特许, stats: [每年威望 +1]}
concepts:
  guild: {zh: 行会, en: Guild}
events:
  - id: al_guild.1
    title: 谁来承担费用？
    desc: '[guild]提议修建会馆。'
    design_intent: 让玩家权衡眼前支出与长期收益。
    facets: {stage: prep}
    conditions: [拥有城镇]
    options:
      - name: 授予特许
        ai: 60
        effects:
          - {summary: 颁发特许状, refs: [charter], duration: {years: 5}, follow_up: al_guild.2}
      - name: 暂缓决定
        effects: [节省开支]
  - id: al_guild.2
    title: 会馆落成
    facets: {stage: opening}
    options: [{name: 举行庆典, effects: [威望 +5]}]
```

## Draft schema

JSON uses the same keys, arrays and objects. **Text** means a string or a mapping with `zh`, `en` or both. Plain strings containing Chinese characters default to Chinese. Other strings default to English. Quote YAML text that resembles a boolean, date or number. Lists of text, sources, effects and references also accept one item.

| Field | Accepted values |
| --- | --- |
| `meta` | `site_id`, Text `title`, `subtitle`, `design_notes` (collapsible overview), and the filters and statuses below |
| `meta.categories` | ID-to-Text mapping or list of `{id, zh, en}`. Undeclared categories register automatically. |
| `meta.facets` | List of `{id, label: Text, values: [{id, zh, en, color?}]}`. Missing dimensions and values register automatically. Colors use hex strings or the built-in palette. |
| `meta.review_statuses` | Ordered list of Text. Defaults are 未审, 通过, 数值待调, 文案待改, 待重构. Index 0 is unreviewed and indexes 2 onward need work. Keep ordering stable for saved reviews. |
| `definitions` | ID-to-object mapping. Each card accepts `kind` (default `modifier`), Text `name`, Text `desc`, `stats` (list of lines or key/value map), `constants` map, `linked` list of `{phase, effects}` and optional source fields. A name alone is sufficient. |
| `concepts` | ID-to-Text mapping for tokens such as `[guild]` or `[guild\|e]`. |
| `events[]` | Unique string `id`, Text `title`, `historical_info`, `design_intent` (alias `rationale`), optional `type`, `outcome`, `image` strings. Image paths are metadata only. |
| Event descriptions | `desc` or `descriptions` as Text or list of `{text: Text, condition?: Text}`. |
| Event grouping | `category` defaults to `draft`. `facets` or `tags` maps each dimension to a value ID or list of IDs. A flat list becomes the `tags` dimension. |
| Event flags | Set `hidden`, `fire_only_once`, `major`, `minor`, `orphan` booleans directly or inside `flags`. A list of enabled flag names also works. |
| Event timing | `dynamic_historical_event` or `dhe` accepts `{tags: [AAA], from: 1400, to: 1500, monthly_chance: 3}`. Each field is optional. |
| Event sources | `firing_sources` or `triggers_from` is a list of strings or objects with optional `kind`, Text `label` and `summary`, string lists `chain` and `guards`, numeric `weight` and `total_weight`, `delay`, Text list `conditions`, `dispatch`, `source_file`, `line_number`. |
| Event logic | `conditions` or `trigger` is a list of Text. `trigger_raw` holds script. `immediate` or `immediate_effects`, and `after` or `after_effects`, are effect lists. |
| `options[]` per event | Text `name` and `design_note`, `trigger` or `condition` as Text or a list of Text (one condition per line), booleans `historical_option`, `fallback`, `exclusive`, Text list `custom_tooltips` or `tooltips`, `effects` list, `raw` script. |
| Option AI | `ai` or `ai_chance` as number, string or `{kind?, base, factors?, note?}`. Factors are Text or `{operations: [string], condition?: Text}`. |
| Effects | Text or `{summary: Text, detail?: Text, context?: [Text], duration?, refs?: [id], follow_up?: [event_id], raw?}`. A reference can also be `{key, action, duration?, guards?}`. Use `action: unlock_building_effect` for an explicit unlock. |
| Shared fields | Duration and delay accept a string or a map of `years`, `months`, `weeks`, `days`. Source fields `source_file`, `line_number`, `raw` are optional. A follow-up becomes a jump when its target is in this export. |

## Project profiles

Pass `--profile guild-profile.yaml` or a JSON equivalent. CLI overrides take precedence over profile settings, which override the draft's metadata. A profile can replace any metadata field. Keep mod-specific terms here.

```yaml
site_id: guild
title: {zh: 行会记录, en: Guild Records}
subtitle: 第一轮审阅
categories:
  - {id: history, zh: 史实, en: Historical, match: {dhe: true}, order: 1}
  - {id: guild, zh: 行会, en: Guild, match: {namespace: '^al_guild$'}, order: 2}
facets:
  - id: stage
    label: {zh: 阶段, en: Stage}
    values:
      - {id: prep, zh: 筹备, en: Prep, match: {id: '\.1$'}, color: '#d79468'}
terms:
  guild_active: {zh: 行会运作中, en: Guild active}
variable_labels:
  guild_fame: {zh: 行会声望, en: Guild reputation}
metric_rules:
  - {pattern: 'guild_level_(\d+)', zh: '等级 {0}', en: 'Level {0}'}
ignore_missing_sources: [al_guild.99]
```

A `match` string is a case-insensitive regex over ID, namespace, source path and raw script. A mapping combines fields with AND (`id`, `namespace`, `file`, `raw`, `dhe` boolean). Lists give alternatives. The first matching category wins in ascending order. Every matching facet value applies. Unmatched script events retain the namespace or the `dhe` group in mixed collections. Metric patterns match the full variable name without its scope prefix. Use `true` for `ignore_missing_sources` to suppress all missing dispatch warnings.

## Review and revise

Script exports show up to 20 distinct dispatch paths per event and six per entry point. The final row counts omitted paths. A ↻ marks a cycle. For scripted effects longer than 12,000 characters, the source preview shows the first 8,000 and points to the original file and line. The exporter still scans the complete helper for references. Injected definitions show the contributing snippets and their locations.

1. Use gitignored workspace scratch space such as `tmp/event_review/<slug>/` (check the workspace ignore rules), or `sites/<slug>/` for a maintained bundle. Share the printed URI as a clickable [local catalogue](file:///C:/path/to/workspace/tmp/event_review/guild/index.html), substituting the actual path. Keep all five files together.
2. Search titles, effects, scripts and notes. Combine filters, use ↑ and ↓ to browse, or sort the comparison table and select a row. Check source and definition foldouts for unresolved dynamic values. Static tracing follows literal IDs and helper names. It cannot evaluate runtime scopes, substitutions or probabilities.
3. Mark events and add notes. Browser storage for local files varies by browser and path. If saved data is corrupt, the workbench leaves it untouched and keeps new edits in memory. Export Markdown before moving the folder or closing a session when persistence is unavailable. The report includes all marked events even when filtered.
4. Ask the reviewer to return the Markdown. Apply notes by event ID, regenerate with the same site ID and rerun with `--check`. Run `& $env:EU5_PYTHON .eu5-base/scripts/test_event_review_site.py` for offline regression checks with Node.js.
