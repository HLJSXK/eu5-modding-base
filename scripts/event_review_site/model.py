"""Shared text, labels, category and facet rules for both exporters."""
from hashlib import sha256
import json
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import yaml


COLORS = ("#d79468", "#88c39b", "#e3ba62", "#a6a4dd", "#82bad6", "#d4909d")
STATUSES = [dict(zh=zh, en=en) for zh, en in (
    ("未审", "Unreviewed"), ("通过", "Approved"), ("数值待调", "Balance"),
    ("文案待改", "Copy"), ("待重构", "Rework"))]
FLAGS = ("hidden", "fire_only_once", "major", "minor", "orphan")
OPTION_FLAGS = ("historical_option", "fallback", "exclusive")


def load(path):
    body = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".json":
            value = json.loads(body)
        else:
            value = yaml.safe_load(body)
    except (ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from None
    return mapping(value, str(path))


def mapping(value, field):
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a mapping")
    return value


def many(value):
    return value if isinstance(value, list) else ([] if value is None else [value])


def text(value):
    if isinstance(value, dict):
        return {k: str(value[k]) for k in ("zh", "en") if value.get(k) is not None}
    if value is None or value == "":
        return {}
    s = str(value)
    return {"zh" if re.search(r"[\u3400-\u9fff]", s) else "en": s}


def validate_profile(profile):
    mapping(profile, "profile")
    for field in ("terms", "variable_labels"):
        mapping(profile.get(field, {}), field)
    rules = profile.get("metric_rules", [])
    if not isinstance(rules, list):
        raise ValueError("metric_rules must be a list")
    for i, rule in enumerate(rules):
        field = f"metric_rules[{i}]"
        mapping(rule, field)
        pattern = rule.get("pattern") or rule.get("match")
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"{field} needs a string pattern or match")
        labels = mapping(rule.get("label", rule), field + ".label")
        if not any(lang in labels for lang in ("zh", "en")) or any(
                not isinstance(labels.get(lang, ""), str) for lang in ("zh", "en")):
            raise ValueError(f"{field} needs zh or en text")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"{field}: {exc}") from None
    for field in ("categories", "facets"):
        for row in entries(profile.get(field, []), field):
            if "values" in row:
                list(entries(row["values"], f"{field}.{row['id']}.values"))


def entries(items, field="filter"):
    if not isinstance(items, (dict, list)):
        raise ValueError(f"{field} must be a list or mapping")
    if isinstance(items, dict):
        if any(isinstance(v, list) for v in items.values()):
            raise ValueError(f"{field} labels must be text or mappings")
        items = [dict(v if isinstance(v, dict) else {"label": v}, id=str(k)) for k, v in items.items()]
    for row in items:
        if isinstance(row, str):
            row = {"id": row}
        mapping(row, field)
        if not isinstance(row.get("id"), (str, int)) or not str(row["id"]).strip():
            raise ValueError(f"{field} needs a nonempty id")
        if not isinstance(row.get("order", 999), (int, float)):
            raise ValueError(f"{field} order must be a number")
        key = str(row["id"])
        yield {**row, "id": key, "label": text(row.get("label", row)) or text(key)}


def merge_entries(left, right):
    merged = {row["id"]: row for row in entries(left if left is not None else [])}
    for row in entries(right):
        old = merged.get(row["id"], {})
        if "values" in row:
            row["values"] = merge_entries(old.get("values"), row["values"])
        merged[row["id"]] = {**old, **row}
    return list(merged.values())


def matches(row, event):
    rule = row.get("match", row.get("regex"))
    if rule is None:
        rule = {k: row[k] for k in ("namespace", "file", "id_regex", "dhe", "raw") if k in row}
    if isinstance(rule, list):
        return any(matches({"match": r}, event) for r in rule)
    if not isinstance(rule, dict):
        return bool(re.search(str(rule), " ".join(str(event.get(k, "")) for k in
                              ("id", "namespace", "source_file", "raw")), re.I))
    for k, pattern in rule.items():
        if k == "dhe":
            if bool(event.get("dynamic_historical_event")) != pattern:
                return False
            continue
        field = {"file": "source_file", "filename": "source_file", "id_regex": "id"}.get(k, k)
        if not any(re.search(str(p), str(event.get(field, "")), re.I) for p in many(pattern)):
            return False
    return bool(rule)


def finish(data, args, defaults, profile):
    events = data["events"]
    seen = set()
    for e in events:
        if e["id"] in seen:
            raise ValueError(f"Duplicate event ID {e['id']}")
        seen.add(e["id"])
    if not events:
        raise ValueError("No matching events")

    config = {**defaults, **profile}
    title = text(config.get("title"))
    if args.title:
        title["zh"] = args.title
    if args.title_en:
        title["en"] = args.title_en
    site_id = args.site_id or config.get("site_id")
    if not site_id:
        seed = (title.get("en") or title.get("zh")) if args.draft else defaults["slug"]
        seed = seed or defaults["slug"]
        site_id = re.sub("[^a-z0-9_-]+", "-", seed.lower()).strip("-")
        if not site_id:
            site_id = "events-" + sha256(seed.encode()).hexdigest()[:10]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", str(site_id)):
        raise ValueError("site_id must use letters, digits, _ or -")
    if not isinstance(config.get("review_statuses", STATUSES), list):
        raise ValueError("review_statuses must be a list")
    statuses = [text(s) for s in config.get("review_statuses", STATUSES)]
    if not statuses or not all(statuses):
        raise ValueError("review_statuses needs at least one label")
    categories = sorted(entries(config.get("categories", [])), key=lambda r: r.get("order", 999))
    cats = {r["id"]: r["label"] for r in categories}
    dimensions = {d["id"]: d for d in entries(config.get("facets", []))}
    for e in events:
        for c in categories:
            if matches(c, e):
                e["category"] = c["id"]
                break
        cats.setdefault(e["category"], text(e["category"]))
        facets = e.setdefault("facets", {})
        for key in facets:
            dimensions.setdefault(key, {"id": key, "label": text(key)})
    filters = []
    for key, dim in dimensions.items():
        rules = list(entries(dim.get("values", [])))
        values = {r["id"]: r for r in rules}
        for e in events:
            selected = e["facets"].setdefault(key, [])
            for r in rules:
                if r["id"] not in selected and matches(r, e):
                    selected.append(r["id"])
            for v in selected:
                values.setdefault(v, {"label": text(v)})
        choices = []
        for i, (v, row) in enumerate(values.items()):
            color = str(row.get("color", ""))
            if not re.fullmatch(r"#(?:[a-fA-F0-9]{3,4}|[a-fA-F0-9]{6}|[a-fA-F0-9]{8})", color):
                color = COLORS[i % len(COLORS)]
            choices.append(dict(id=v, **row["label"], color=color))
        if choices:
            filters.append(dict(id=key, label=dim["label"], values=choices))
    data["meta"] = dict(site_id=str(site_id), title=title or text(defaults["slug"]),
                        subtitle=text(args.subtitle or config.get("subtitle")),
                        design_notes=text(config.get("design_notes")), review_statuses=statuses,
                        categories=[dict(id=k, **v) for k, v in cats.items()], facets=filters)
    return data
