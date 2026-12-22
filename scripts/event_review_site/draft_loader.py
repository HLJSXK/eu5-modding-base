"""Convert compact design notes into the same records as parsed game scripts."""
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from .model import FLAGS, OPTION_FLAGS, load, many, mapping, merge_entries, text


def position(row):
    return {k: row[k] for k in ("source_file", "line_number", "raw") if row.get(k)}


def texts(values):
    return [text(v) for v in many(values)]


def strings(values):
    return [str(v) for v in many(values)]


def effects(values):
    result = []
    for value in many(values):
        row = value if isinstance(value, dict) else {}
        refs = []
        for ref in many(row.get("refs")):
            r = ref if isinstance(ref, dict) else {"key": str(ref)}
            refs.append(dict(key=str(r["key"]), action=r.get("action", row.get("action", "")),
                             duration=r.get("duration"), guards=strings(r.get("guards"))))
        result.append(dict(action=row.get("action", ""), summary=text(row.get("summary", value)),
                           detail=text(row.get("detail")), context=texts(row.get("context")),
                           duration=row.get("duration"), refs=refs, scripts=[],
                           follow_up=strings(row.get("follow_up")), **position(row)))
    return result


def option(value):
    row = value if isinstance(value, dict) else {"name": value}
    trigger = row.get("trigger") if "trigger" in row else row.get("condition")
    if isinstance(trigger, list):
        lines = [line for line in texts(trigger) if line]
        trigger = {lang: "\n".join(line.get(lang) or line.get("en") or line.get("zh") or ""
                                   for line in lines) for lang in ("zh", "en") if lines}
    ai = row.get("ai", row.get("ai_chance"))
    if ai is not None:
        if not isinstance(ai, dict):
            ai = {"base": ai}
        ai = dict(kind=ai.get("kind", "ai_chance"), base=ai.get("base", "—"),
                  factors=many(ai.get("factors")), note=text(ai.get("note")))
    return dict(name=text(row.get("name", row)), trigger=text(trigger) or None,
                ai=ai, design_note=text(row.get("design_note")),
                custom_tooltips=texts(row.get("custom_tooltips", row.get("tooltips"))),
                effects=effects(row.get("effects")), **position(row),
                **{k: bool(row.get(k)) for k in OPTION_FLAGS})


def event(row):
    mapping(row, "event")
    if not isinstance(row.get("id"), str) or not row["id"].strip():
        raise ValueError("Each event requires a nonempty string id")
    descriptions = []
    for d in many(row.get("desc", row.get("descriptions"))):
        item = d if isinstance(d, dict) else {}
        descriptions.append(dict(text=text(item.get("text", d)), condition=text(item.get("condition"))))
    tags = row.get("facets", row.get("tags", {}))
    if not isinstance(tags, dict):
        tags = {"tags": tags}
    flags = row.get("flags", {})
    if isinstance(flags, list):
        flags = dict.fromkeys(flags, True)
    mapping(flags, "flags")
    sources = []
    for value in many(row.get("firing_sources", row.get("triggers_from"))):
        s = value if isinstance(value, dict) else {"summary": value}
        sources.append({**s, "chain": strings(s.get("chain")), "guards": strings(s.get("guards")),
                        "conditions": texts(s.get("conditions")), "label": text(s.get("label")),
                        "summary": text(s.get("summary", s))})
    dhe = row.get("dynamic_historical_event", row.get("dhe"))
    if dhe is not None:
        dhe = {**mapping(dhe, "dhe"), "tags": strings(dhe.get("tags"))}
    if not isinstance(row.get("options", []), list):
        raise ValueError(f"{row['id']}.options must be a list")
    return dict(id=row["id"].strip(), title=text(row.get("title")), desc=descriptions,
                historical_info=text(row.get("historical_info")) or None,
                design_intent=text(row.get("design_intent", row.get("rationale"))) or None,
                category=str(row.get("category") or "draft"), facets={str(k): strings(v) for k, v in tags.items()},
                dynamic_historical_event=dhe, firing_sources=sources,
                conditions=texts(row.get("conditions", row.get("trigger"))), trigger=row.get("trigger_raw"),
                immediate_effects=effects(row.get("immediate", row.get("immediate_effects"))),
                after_effects=effects(row.get("after", row.get("after_effects"))),
                options=[option(o) for o in row.get("options", [])], issues=[], **position(row),
                **{k: row.get(k, "") for k in ("type", "image", "outcome")},
                **{k: bool(row.get(k, flags.get(k))) for k in FLAGS})


def definition(key, value):
    d = value if isinstance(value, dict) else {"name": value}
    stats = d.get("stats", d.get("effects", []))
    if isinstance(stats, dict) and not {"zh", "en"} & stats.keys():
        stats = [f"{k} = {v}" for k, v in stats.items()]
    return dict(kind=d.get("kind", d.get("type", "modifier")), name=text(d.get("name", d.get("title", d))) or text(key),
                desc=text(d.get("desc", d.get("description"))), stats=many(stats), constants=d.get("constants", {}),
                linked=[dict(phase=l["phase"], effects=effects(l.get("effects"))) for l in d.get("linked", [])],
                **position(d))


def load_drafts(paths):
    meta = {"slug": paths[0].stem}
    events, definitions, concepts, issues = [], {}, {}, []
    for path in paths:
        doc = load(path)
        fields = mapping(doc.get("meta", {}), "meta")
        for key, value in fields.items():
            meta[key] = merge_entries(meta.get(key), value) if key in ("categories", "facets") else value
        for key, value in mapping(doc.get("definitions", {}), "definitions").items():
            definitions[str(key)] = definition(str(key), value)
        for key, value in mapping(doc.get("concepts", {}), "concepts").items():
            concepts[str(key).removeprefix("game_concept_")] = text(value)
        if not isinstance(doc.get("events"), list):
            raise ValueError(f"{path}: events must be a list")
        for i, row in enumerate(doc["events"]):
            try:
                events.append(event(row))
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"{path} events[{i}]: {exc}") from None
    for e in events:
        groups = [e["immediate_effects"], e["after_effects"], *(o["effects"] for o in e["options"])]
        missing = {r["key"] for group in groups for f in group for r in f["refs"]} - definitions.keys()
        e["issues"] = [f"Missing definition: {k}" for k in sorted(missing)]
        issues.extend(f"{e['id']} · {msg}" for msg in e["issues"])
    return dict(events=events, definitions=definitions, concepts=concepts, scripts={}, issues=issues), meta
