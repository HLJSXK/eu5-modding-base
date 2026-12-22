"""Select events from a workspace and build the review records."""
from contextlib import contextmanager
from dataclasses import replace
from glob import glob, has_magic
import os
from pathlib import Path
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from .model import FLAGS, OPTION_FLAGS, many
from .parser import duration, parse, read
from .resources import FOLDERS, Resources, reference
from .terms import Vocabulary, bilingual
from .tracing import EVENT_ID, LISTS, dispatch, firing_sources


MAX_HELPER_VISITS = 4096


def roots(path, workspace):
    path = path.resolve()
    src = path / "src" if (path / "src").is_dir() else path
    if (path / "in_game/events").is_dir():
        mod = path
    elif (src / "in_game/events").is_dir():
        mod = src
    elif (src / "stable/in_game/events").is_dir():
        mod = src / "stable"
    else:
        matches = [p.parent.parent for p in src.glob("*/in_game/events") if p.is_dir()]
        if len(matches) != 1:
            raise ValueError(f"{path}: specify one mod root containing in_game/events")
        mod = matches[0]
    default = path
    if mod.parent.name == "src":
        default = mod.parent.parent
    elif mod.name == "src":
        default = mod.parent
    return mod, workspace.resolve() if workspace else default


def selected_files(args, mod, workspace):
    folder = mod / "in_game/events"
    paths = set(folder.rglob("*.txt")) if args.all or not args.events else set()
    for pattern in args.events:
        # A broad **/*.txt must not pull common, localization or scratch files into the AST.
        search = (folder, mod) if has_magic(pattern) else (mod, folder)
        for root in (*search, workspace, args.mod_root, Path.cwd()):
            hits = [(root / p).resolve() for p in glob(pattern, root_dir=root, recursive=True)
                    if Path(p).suffix.lower() == ".txt" and (root / p).is_file()]
            if hits:
                paths.update(hits)
                break
        else:
            raise ValueError(f"No event files match {pattern}")
    return sorted(paths)


def select(args, mod, workspace):
    pattern = re.compile(args.match, re.I) if args.match else None
    parsed, nodes = {}, []
    for path in selected_files(args, mod, workspace):
        body = read(path)
        if args.namespace and not any(ns in body for ns in args.namespace):
            continue
        if pattern and not pattern.search(path.name) and not any(
                pattern.search(token) or pattern.search(token.partition(".")[0])
                for token in re.findall(r"[\w-]+(?:\.\d+)?", body)):
            continue
        ns = ""
        parsed[path] = parse(body, path)
        for node in parsed[path]:
            if node.key == "namespace":
                ns = node.value
                continue
            node.key = node.key.split(":")[-1]
            if not EVENT_ID.fullmatch(node.key):
                continue
            namespace = ns or node.key.split(".")[0]
            if args.namespace and namespace not in args.namespace:
                continue
            if pattern and not any(pattern.search(v) for v in (path.name, namespace, node.key)):
                continue
            nodes.append((path, namespace, node))
    if not nodes:
        raise ValueError("No matching events")
    return nodes, parsed


def ai_data(n):
    if not n.raw:
        return None
    factors = []
    for c in n.children:
        if c.key in ("value", "base", "factor"):
            continue
        ops = [a for a in c.children if a.key in ("add", "subtract", "factor", "multiply", "divide", "value")]
        factors.append(dict(operations=[a.raw for a in ops] or [c.raw],
                            condition="\n".join(a.raw for a in c.children if a not in ops)))
    return dict(kind=n.key, raw=n.raw, base=n.get("value") or n.get("base") or n.get("factor") or n.value,
                factors=factors)


class Exporter:
    def __init__(self, mod, workspace, base, profile):
        self.mod, self.workspace, self.base = mod, workspace, base
        self.resources = Resources(mod, base)
        self.terms = Vocabulary(profile)
        self.ignore = profile.get("ignore_missing_sources", [])
        self.objects, self.scripts = {}, {}
        self.values = self.resources.values
        self.localized = self.resources.localized
        self.issues = self.resources.issues

    def location(self, path, node):
        if path.is_relative_to(self.base) and not path.is_relative_to(self.mod):
            filename = "vanilla/" + path.relative_to(self.base).as_posix()
        else:
            filename = Path(os.path.relpath(path, self.workspace)).as_posix()
        return dict(source_file=filename, line_number=node.line)

    @contextmanager
    def capture_issues(self, record):
        # A nested definition may produce an issue already present in its caller.
        outer = self.issues.copy()
        self.issues.clear()
        try:
            yield
        finally:
            record["issues"] = sorted(self.issues)
            self.issues.update(outer)

    def definition(self, layers, helper=False):
        _, node = layers[-1]
        sources, snippets = [], []
        for src, part in layers:
            location = self.location(src, part)
            sources.append(dict(op_kind=part.op_kind, **location))
            where = f"{location['source_file']}:{location['line_number']}"
            raw = part.raw
            if helper and len(raw) > 12_000:
                raw = raw[:8_000] + f"\n# ... truncated ({len(raw)} chars total; see {where})"
            snippets.append(f"# {where}\n{raw}" if len(layers) > 1 else raw)
        if len(layers) > 1:
            node = replace(node, children=[c for _, part in layers for c in part.children])
        record = dict(raw="\n\n".join(snippets), issues=[], **sources[-1])
        if len(sources) > 1:
            record["sources"] = sources
        return node, record

    def register(self, kind, key):
        if key in self.objects:
            self.issues.update(self.objects[key]["issues"])
            return
        layers = self.resources.lookup_definition(FOLDERS.get(kind, kind + "s"), key)
        if not layers:
            self.issues.add(f"Missing {kind}: {key}")
            return
        node, entry = self.definition(layers)
        self.objects[key] = entry
        with self.capture_issues(entry):
            self.describe_object(entry, node, kind, key)

    def describe_object(self, entry, node, kind, key):
        loc_key = "STATIC_MODIFIER_NAME_" + key if kind == "modifier" else key
        if loc_key != key and not any(self.resources.lookup(loc_key, lang) for lang in ("zh", "en")):
            loc_key = key
        stats = []
        for c in node.children:
            if kind in ("modifier", "demand"):
                if c.key not in ("game_data", "hidden", "category", "icon"):
                    stats.append(c.raw)
            elif ("modifier" in c.key or c.key.startswith("on_") or c.key in
                  ("unique_production_methods", "effect", "years", "months", "estate", "ability", "chance")):
                stats.append(c.raw)
        constants = {c.value: self.values[c.value] for c, _ in node.walk() if c.value in self.values}
        entry.update(kind=kind, name=self.localized(loc_key), stats=stats, constants=constants, linked=[])
        for c in node.children:
            if c.key.startswith("on_") or c.key == "effect":
                entry["linked"].append(dict(phase=c.key, effects=self.effects(c)))

    def helper_info(self, name):
        if name in self.scripts:
            info = self.scripts[name]
            self.issues.update(info["issues"])
            return info
        layers = self.resources.lookup_definition("scripted_effects", name)
        if not layers:
            return None
        node, info = self.definition(layers, helper=True)
        info.update(calls=[], refs=[], variables=[], follow_up=[])
        self.scripts[name] = info
        with self.capture_issues(info):
            self.describe_helper(info, node, name)
        return info

    def describe_helper(self, info, node, name):
        for c, ancestors in node.walk():
            if any(p.key in ("limit", "trigger") for p in ancestors):
                continue
            guards = [p.first("limit").raw for p in ancestors if p.first("limit").raw]
            if target := dispatch(c, ancestors):
                info["follow_up"].append(target)
            if c.op == "=" and c.key != name and self.resources.lookup_definition("scripted_effects", c.key):
                info["calls"].append(dict(key=c.key, guards=guards))
            if ref := reference(c):
                self.register(*ref)
                info["refs"].append(dict(action=c.key, key=ref[1], duration=duration(c), guards=guards))
            if c.key in ("set_variable", "remove_variable", "change_variable"):
                info["variables"].append(dict(action=c.key, name=c.get("name") or c.value,
                                              raw=c.raw, guards=guards))

    def related(self, key):
        stack = [(key, frozenset(), ())]
        visits = 0
        while stack:
            name, seen, inherited = stack.pop()
            if name in seen:
                continue
            if visits >= MAX_HELPER_VISITS:
                self.issues.add(f"Scripted effect traversal truncated: {key}")
                break
            info = self.helper_info(name)
            if info:
                visits += 1
                yield name, info, inherited
                path = seen | {name}
                for call in reversed(info["calls"]):
                    stack.append((call["key"], path, inherited + tuple(call["guards"])))

    def effect(self, n, context):
        k = n.key
        value = n.get("value") or n.get("scale") or n.value
        amount = self.values.get(value, value)
        target = n.get("type").split(":")[-1]
        args = n.get("name") or n.get("target") or target
        refs, scripts, following = [], [], []
        if ref := reference(n):
            self.register(*ref)
            refs.append(dict(action=k, key=ref[1], duration=duration(n), guards=[]))
        if event := dispatch(n):
            following.append(event)
        if k in LISTS:
            following.extend(dispatch(child, (n,)) for child in n.children
                             if EVENT_ID.fullmatch(dispatch(child, (n,))))
        for script, info, inherited in self.related(k):
            scripts.append(script)
            refs.extend(dict(r, via=script, guards=[*inherited, *r["guards"]]) for r in info["refs"])
            following.extend(info["follow_up"])
        negative = amount.startswith("-")
        keys = [k + "_tt" + ("_neg" if negative else ""),
                k.upper() + "_GLOBAL" + ("_NEG" if negative else "")]
        if k == "custom_tooltip":
            tooltip = self.localized(n.value or n.get("text"))
        else:
            tooltip = next((self.localized(t, False) for t in keys
                            if any(self.resources.lookup(t, lang) for lang in ("zh", "en"))), None)

        def summary(lang):
            label = self.terms.label
            if k == "custom_tooltip":
                return (tooltip and tooltip[lang]) or n.value or n.get("text")
            if tooltip and tooltip[lang]:
                return re.sub(r"\$VALUE(?:\|[^$]+)?\$", lambda _: amount.lstrip("-"), tooltip[lang])
            if k in ("set_variable", "remove_variable", "change_variable"):
                change = n.get("value") or n.get("add")
                return label(k, lang) + " " + label(args or n.value, lang) + (" = " + change if change else "")
            if refs or following:
                return label(k, lang)
            title = label(k, lang)
            if target:
                title += " · " + label(target, lang)
            if re.fullmatch(r"\d*\.?\d+", amount):
                return title + " +" + amount
            return title + " " + (amount or n.raw)

        return dict(action=k, raw=n.raw, value=value, amount=amount, target=target,
                    summary=bilingual(summary), context=context, duration=duration(n), refs=refs,
                    scripts=list(dict.fromkeys(scripts)), follow_up=list(dict.fromkeys(following)), tooltip=tooltip)

    def effects(self, parent, context=(), *, option=False):
        result = []
        for c in parent.children:
            if c.key in ("name", "trigger", "ai_chance", "ai_will_select", "historical_option",
                         "fallback", "exclusive", "limit", "text"):
                continue
            if parent.key == "custom_tooltip" and c.key == "subject":
                continue
            if c.key == "custom_tooltip":
                if not option and (c.value or c.get("text")):
                    result.append(self.effect(c, context))
                result.extend(self.effects(c, context, option=option))
                continue
            # Keep conditional scopes around nested dispatches even for mod-specific scopes.
            wrapper = c.key in ("root", "owner", "random_list", "if", "else", "else_if",
                                "hidden_effect", "market", "capital") or c.key.isdigit()
            wrapper |= c.key.startswith(("scope:", "c:", "every_", "random_", "ordered_"))
            container = c.children and c.key not in LISTS and not (reference(c) or dispatch(c))
            if container and (wrapper or any(
                    dispatch(child, parents) or reference(child)
                    or self.resources.lookup_definition("scripted_effects", child.key)
                    for child, parents in c.walk())):
                def describe(lang):
                    guard = c.first("limit")
                    return self.terms.label(c.key, lang) + (" " + self.terms.condition(guard, lang) if guard.raw else "")
                result.extend(self.effects(c, context + (bilingual(describe),), option=option))
            else:
                result.append(self.effect(c, context))
        return result

    def option(self, n, *, required=True):
        ai = n.first("ai_chance") if n.first("ai_chance").raw else n.first("ai_will_select")
        tips = [self.localized(c.value or c.get("text")) for c, parents in n.walk()
                if c.key == "custom_tooltip" and not any(p.key in ("trigger", "limit") for p in parents)]
        return dict(raw=n.raw, name=self.localized(n.get("name"), required=required), trigger=n.first("trigger").raw,
                    custom_tooltips=tips, ai=ai_data(ai), effects=self.effects(n, option=True),
                    **{flag: n.get(flag) == "yes" for flag in OPTION_FLAGS})

    def event(self, path, ns, n, sources, category):
        dhe = n.first("dynamic_historical_event")
        required = n.get("hidden") != "yes"
        descriptions = []
        for c in n.children:
            if c.key in ("desc", "triggered_desc"):
                if c.value:
                    descriptions.append(dict(text=self.localized(c.value, required=required), condition=""))
                for item, parents in c.walk((c,)):
                    if item.key in ("desc", "text", "description") and item.value:
                        condition = "\n".join(p.first("trigger").raw for p in parents if p.first("trigger").raw)
                        descriptions.append(dict(text=self.localized(item.value, required=required),
                                                 condition=condition))

        if not sources and self.ignore is not True and n.key not in many(self.ignore):
            self.issues.add("No firing source: " + n.key)
        return dict(id=n.key, namespace=ns, category=category, game_category=n.get("category"),
                    title=self.localized(n.get("title"), required=required), desc=descriptions,
                    historical_info=self.localized(n.get("historical_info")),
                    type=n.get("type"), outcome=n.get("outcome"), image=n.get("image"),
                    illustration=n.first("illustration").raw or n.first("illustration_tags").raw,
                    dynamic_historical_event=({"tags": [x.value for x in dhe.all("tag")],
                                               **{k: dhe.get(k) for k in ("from", "to", "monthly_chance")}}
                                              if dhe.raw else None),
                    firing_sources=sources, raw=n.raw,
                    options=[self.option(c, required=required) for c in n.all("option")],
                    conditions=self.terms.conditions(n.first("trigger")),
                    immediate_effects=self.effects(n.first("immediate")), after_effects=self.effects(n.first("after")),
                    **{k: n.first(k).raw for k in ("trigger", "immediate", "after", "weight_multiplier")},
                    **{k: n.get(k) == "yes" for k in FLAGS},
                    **self.location(path, n))

    def build(self, nodes, parsed):
        sources = firing_sources(self, nodes, parsed)
        mixed = len({bool(n.first("dynamic_historical_event").raw) for _, _, n in nodes}) > 1
        events, issues = [], []
        for path, ns, n in nodes:
            self.issues.clear()
            category = "dhe" if mixed and n.first("dynamic_historical_event").raw else ns or path.stem
            event = self.event(path, ns, n, sources[n.key], category)
            event["issues"] = sorted(self.issues)
            issues.extend(f"{n.key} · {msg}" for msg in event["issues"])
            events.append(event)
        return dict(events=events, definitions=self.objects, scripts=self.scripts,
                    concepts=self.resources.glossary(), issues=issues)


def load_scripts(args, profile):
    mod, workspace = roots(args.mod_root, args.workspace_root)
    nodes, parsed = select(args, mod, workspace)
    exporter = Exporter(mod, workspace, args.base_ref.resolve(), profile)
    data = exporter.build(nodes, parsed)
    slug = workspace.name if mod.name in ("src", "stable") else mod.name
    return data, dict(slug=slug, title={"zh": f"{slug} · 事件审阅", "en": f"{slug} · Event Review"})
