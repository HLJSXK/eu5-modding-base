"""Trace selected dispatches backwards through scripted effects and on-action lists."""
from collections import Counter, defaultdict
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from .parser import common, definitions, duration, read

EVENT_ID = re.compile(r"[\w-]+\.\d+")
TRIGGERS = {"trigger_event", "trigger_event_silently", "trigger_event_non_silently"}
LISTS = {"events", "random_events", "first_valid"}
ON_ACTION_LISTS = {"on_actions", "random_on_actions", "random_on_action", "first_valid_on_action", "fallback"}
FOLDERS = (
    "on_action", "situations", "generic_actions", "international_organizations", "decisions",
    "parliament_issues", "missions", "mission_task_defs", "disasters", "expedition_types",
    "building_types", "character_interactions", "country_interactions", "diplomatic_actions",
    "scripted_guis", "laws", "estate_privileges", "government_reforms", "cabinet_actions",
    "advances", "religious_aspects", "holy_sites", "subject_types", "estates", "pop_types",
    "unit_abilities", "diseases", "formable_countries", "heir_selections",
    "international_organization_special_statuses", "movements", "parliament_agendas",
    "peace_treaties", "rebel_demands", "regencies", "resolutions", "scripted_relations",
    "scripted_effects", "events",
)
MAX_PATHS = 20
MAX_PER_ENTRY = 6


def dispatch(n, parents=()):
    if n.key in TRIGGERS:
        return n.get("id") or n.value
    if parents and parents[-1].key in LISTS and n.key != "delay":
        return n.get("id") or n.value or n.key
    return ""


def candidate_blocks(mod, ids, parsed):
    # Only helpers and on-actions can introduce new names to search for.
    names = set(ids)
    pending = {}
    for kind in ("scripted_effects", "on_action"):
        for path in common(mod, kind):
            body = read(path)
            pending[path] = kind, body, set(re.findall(r"[\w.-]+", body))
    while True:
        candidates = [p for p, (_, _, words) in pending.items() if not words.isdisjoint(names)]
        if not candidates:
            break
        for path in candidates:
            kind, body, _ = pending.pop(path)
            for name, (_, node) in definitions(path, body):
                names.add(name)
                yield kind, name, path, node

    for kind in FOLDERS:
        if kind in ("scripted_effects", "on_action"):
            continue
        paths = common(mod, kind)
        if kind == "events":
            paths = sorted(set(paths) | set((mod / "in_game/events").rglob("*.txt")) | set(parsed))
        for path in paths:
            if path in parsed:
                blocks = parsed[path]
            else:
                body = read(path)
                if names.isdisjoint(re.findall(r"[\w.-]+", body)):
                    continue
                blocks = [node for _, (_, node) in definitions(path, body)]
            for node in blocks:
                name = node.key.split(":")[-1]
                if kind != "events" or EVENT_ID.fullmatch(name):
                    yield "event" if kind == "events" else kind, name, path, node


def chain_for(name, parents):
    return (name, *(p.key for p in parents if p.key.startswith("on_") and p.key != "on_actions"))


def edge(kind, name, path, root, n, parents, delay, exporter):
    guards = [g for p in (root, *parents) for g in p.children if g.key in ("limit", "trigger")]
    chain = list(chain_for(name, parents))
    result = dict(kind=kind, chain=chain, guards=[g.raw for g in guards],
                  conditions=[c for g in guards for c in exporter.terms.conditions(g)],
                  delay=duration(n) or delay, dispatch=n.raw, **exporter.location(path, n))
    for group, branch in zip(parents, (*parents[1:], n)):
        if branch.key.isdigit() and group.key in ("random_list", "random_events",
                                                 "random_on_action", "random_on_actions"):
            result.update(weight=branch.key, total_weight=sum(int(c.key) for c in group.children
                                                            if c.key.isdigit()))
    return result


def upstream_paths(start, callers):
    """Count paths bottom up. Share bounded samples across diamonds, cutting DFS back edges."""
    # A sample is (top entry, linked list of edges, closed cycle).
    done, active = {}, set()
    stack = [(start, False)]
    while stack:
        key, exiting = stack.pop()
        if key in done:
            continue
        upstream = callers.get(key, {})
        if not exiting:
            if key in active:
                continue
            active.add(key)
            stack.append((key, True))
            stack.extend((args[:2], False) for args in reversed(upstream.values()))
            continue
        active.remove(key)
        count, samples, per_entry = 0, [], Counter()
        for args in upstream.values():
            parent = args[:2]
            if parent in active:
                continue
            total, paths = done[parent]
            count += total
            for top, tail, cycle in paths:
                if len(samples) >= MAX_PATHS:
                    break
                if per_entry[top] < MAX_PER_ENTRY:
                    samples.append((top, (args, tail), cycle))
                    per_entry[top] += 1
        if not count:
            count, samples = 1, [(key, None, bool(upstream))]
        done[key] = count, samples
    return done[start]


def combine(item, tail, cycle, exporter):
    edges = [item]
    while tail:
        args, tail = tail
        edges.append(edge(*args, exporter))
    result = {**item, "kind": edges[-1]["kind"]}
    for field in ("chain", "guards", "conditions"):
        result[field] = [v for part in reversed(edges) for v in part[field]]
    for field in ("weight", "total_weight", "delay"):
        for part in edges:
            if part.get(field):
                result[field] = part[field]
                break
    if cycle:
        result["cycle"] = True
    return result


def signature(item):
    return item["kind"], tuple(item["chain"]), item["source_file"], item["line_number"]


def firing_sources(exporter, events, parsed):
    direct = {n.key: {} for _, _, n in events}
    callers = defaultdict(dict)
    for path, _, n in events:
        for dhe in n.all("dynamic_historical_event"):
            item = dict(kind="dhe", chain=[dhe.key], guards=[], conditions=[],
                        dispatch=dhe.raw, **exporter.location(path, dhe))
            direct[n.key][signature(item)] = item

    for kind, name, path, root in candidate_blocks(exporter.mod, direct, parsed):
        delays = {}
        for n, parents in root.walk():
            if n.key in ("limit", "trigger") or any(p.key in ("limit", "trigger") for p in parents):
                continue
            group = parents[-1] if parents else root
            if n.key == "delay" and (group.key in LISTS or group.key in ON_ACTION_LISTS):
                delays[id(group)] = duration(n)
                continue
            args = kind, name, path, root, n, parents, delays.get(id(group), {})
            target = dispatch(n, parents)
            if target in direct:
                item = edge(*args, exporter)
                direct[target].setdefault(signature(item), item)
            if parents and group.key in ON_ACTION_LISTS:
                call = ("on_action", n.value or n.key)
            elif kind == "on_action" and n.key in ON_ACTION_LISTS and n.value:
                call = ("on_action", n.value)
            elif n.key in TRIGGERS and n.get("on_action"):
                call = ("on_action", n.get("on_action"))
            elif n.op in ("=", "?="):
                call = ("scripted_effects", n.key)
            else:
                continue
            # The final location is the dispatch site, so parallel identical calls
            # would produce the same signature at every downstream event.
            callers[call].setdefault((kind, chain_for(name, parents)), args)

    sources, cache = {}, {}
    for target, entries in direct.items():
        result = sources[target] = []
        seen, per_entry, omitted = set(), Counter(), 0
        for item in entries.values():
            key = item["kind"], item["chain"][0]
            if key not in cache:
                cache[key] = upstream_paths(key, callers)
            count, samples = cache[key]
            omitted += count - len(samples)
            for top, tail, cycle in samples:
                if len(result) >= MAX_PATHS or per_entry[top] >= MAX_PER_ENTRY:
                    omitted += 1
                    continue
                source = combine(item, tail, cycle, exporter)
                identity = signature(source)
                if identity not in seen:
                    result.append(source)
                    seen.add(identity)
                    per_entry[top] += 1
        if omitted:
            label = {"zh": f"另有 {omitted} 条来源路径已折叠", "en": f"{omitted} additional dispatch paths omitted"}
            result.append(dict(kind="truncated", label=label, chain=[], guards=[], conditions=[], dispatch=""))
    return sources
