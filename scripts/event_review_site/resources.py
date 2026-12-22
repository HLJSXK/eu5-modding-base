"""Localization, scalar constants and lazy object lookup, with mod precedence."""
from collections import defaultdict
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from .parser import common, definitions, read

LANG = {"zh": "simp_chinese", "en": "english"}
ALIAS = re.compile(r"\$([\w.:-]+)\$")
MAX_EXPANSION = 16_384
LOC = re.compile(r'^[ \t]*([\w.:-]+):\d*[ \t]*"((?:\\.|[^"\\\n])*)"', re.M)
INDEX_TOKEN = re.compile(r'#[^\n]*|"(?:\\.|[^"\\])*"|([\w.-]+)\s*=\s*(?=\{)|[{}]')
FOLDERS = dict(building="building_types", law="laws", advance="advances", policy="policies",
               estate_privilege="estate_privileges", government_reform="government_reforms",
               cabinet_action="cabinet_actions", parliament_issue="parliament_issues",
               modifier="static_modifiers", demand="goods_demand")
ACTIONS = {
    "grant_estate_privilege": "estate_privilege", "revoke_estate_privilege": "estate_privilege",
    "lock_estate_privilege_effect": "estate_privilege", "add_temporary_demand": "demand",
    "construct_building": "building", "change_building_level_in_location": "building",
    "add_reform": "government_reform", "research_advance": "advance",
    **{"add_" + k: k for k in FOLDERS},
}


def reference(n):
    k = n.key
    kind = ACTIONS.get(k)
    if k.startswith(("add_", "remove_")) and k.endswith("_modifier"):
        kind = "modifier"
    elif k.startswith("unlock_") and k.endswith("_effect"):
        kind = k[7:-7]
        kind = {"building_type": "building", "reform": "government_reform",
                "goods_demand": "demand"}.get(kind, kind)
    if kind:
        fields = ("type", kind, "building_type", "name", "target", "privilege", "id")
        target = next((n.get(f) for f in fields if n.get(f)), n.value)
        if (not target or "(" in target or target in ("prev", "root", "this")
                or target.startswith(("scope:", "var:", "local_var:", "global_var:", "$",
                                      "root.", "prev.", "this."))):
            return None
        return kind, target.split(":")[-1]


def object_names(body, nested):
    """Skip comments, strings and nested effect arguments when indexing definitions."""
    depth = 0
    for token in INDEX_TOKEN.finditer(body):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
        elif token[1] and (nested or depth == 0):
            yield token[1]


def constants(root):
    for path in common(root, "script_values"):
        for key, (_, node) in definitions(path):
            value = node.value
            if len(node.children) == 1:
                value = node.get("value")
            yield key, value if re.fullmatch(r"[-+]?\d*\.?\d+", value) else None


def localizations(root, lang):
    for part in ("main_menu", "in_game"):
        folder = root / part / "localization" / LANG[lang]
        for path in sorted(folder.rglob("*.y*ml")):
            yield from LOC.findall(read(path))


class Resources:
    def __init__(self, mod, base):
        self.mod, self.base = mod, base
        roots = (base, mod) if base != mod else (mod,)
        values = {k: v for root in roots for k, v in constants(root)}
        self.values = {k: v for k, v in values.items() if v is not None}
        self.loc = {lang: dict(localizations(mod, lang)) for lang in LANG}
        self.vanilla = self.loc if base == mod else {}
        self.expansions = {}
        self.concepts = set()
        self.issues = set()
        self.files = {}
        self.objects = {}
        self.resolved = {}

    def lookup(self, key, lang):
        if key in self.loc[lang]:
            return self.loc[lang][key]
        if lang not in self.vanilla:
            self.vanilla[lang] = dict(localizations(self.base, lang))
        return self.vanilla[lang].get(key, "")

    def expand(self, key, lang, seen=frozenset()):
        """Cache the text and its diagnostics together for every referencing event."""
        if key in seen or len(seen) >= 64:
            return f"${key}$", {f"Recursive localization: {key}"}, False
        if (lang, key) in self.expansions:
            return self.expansions[lang, key]
        raw = self.lookup(key, lang)
        parts, issues = [], set()
        pos, remaining = 0, MAX_EXPANSION
        for match in ALIAS.finditer(raw):
            prefix = raw[pos:match.start()]
            parts.append(prefix[:remaining])
            remaining -= len(prefix)
            if remaining <= 0:
                remaining = -1
                break
            value, warnings, truncated = self.expand(match[1], lang, seen | {key})
            issues.update(warnings)
            # Unknown tokens can be runtime parameters. Keep them verbatim.
            value = value or match[0]
            parts.append(value[:remaining])
            remaining -= len(value)
            if truncated or remaining < 0:
                remaining = -1
                break
            pos = match.end()
        else:
            parts.append(raw[pos:pos + remaining])
            remaining -= len(raw) - pos
        # Report truncation once for the requested key, not for each nested alias.
        result = "".join(parts), issues, remaining < 0
        self.expansions[lang, key] = result
        return result

    def localized(self, key, required=True):
        if not key:
            return None
        result = {"key": key}
        for lang in LANG:
            raw = self.lookup(key, lang)
            if required and not raw:
                self.issues.add(f"Missing {lang}: {key}")

            expanded, warnings, truncated = self.expand(key, lang)
            self.issues.update(warnings)
            if truncated:
                self.issues.add(f"Localization expansion truncated ({lang}, {MAX_EXPANSION} chars): {key}")
            result["raw_" + lang] = raw
            result[lang] = expanded.replace(r'\"', '"')
            self.concepts.update(re.findall(r"\[([\w.-]+)(?:\|[^\]\n]*)?\]", result[lang]))
        return result

    def glossary(self):
        result = {}
        for token in sorted(self.concepts):
            key = "game_concept_" + token.removeprefix("game_concept_")
            if any(self.lookup(key, lang) for lang in LANG):
                result[token] = self.localized(key, False)
        return result

    def lookup_definition(self, folder, key):
        if (folder, key) not in self.resolved:
            layers = []
            for path, node in self.definition_layers(folder, key):
                layers.append((path, node))
                if node.op_kind not in ("INJECT", "TRY_INJECT"):
                    break
            self.resolved[folder, key] = tuple(reversed(layers))
        return self.resolved[folder, key]

    def definition_layers(self, folder, key):
        # Index candidate files once, then parse only when a referenced ID needs them.
        for root in dict.fromkeys((self.mod, self.base)):
            for name in (("policies", "laws") if folder == "policies" else (folder,)):
                group = root, name
                if group not in self.files:
                    index = self.files[group] = defaultdict(list)
                    for path in common(root, name):
                        for token in set(object_names(read(path), name == "laws")):
                            index[token].append(path)
                for path in reversed(self.files[group].get(key, [])):
                    if path not in self.objects:
                        objects = self.objects[path] = defaultdict(list)
                        for k, (_, node) in definitions(path):
                            objects[k].append(node)
                            if name == "laws":
                                for sub, _ in node.walk():
                                    if sub.children:
                                        objects[sub.key.split(":")[-1]].append(sub)
                    for node in reversed(self.objects[path].get(key, ())):
                        yield path, node
