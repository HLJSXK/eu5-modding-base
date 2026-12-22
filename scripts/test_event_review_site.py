"""Offline integration tests for the shared exporter and its real browser scripts."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if __package__:
    from .export_event_review_site import launcher_bytes
    from .event_review_site.model import validate_profile
    from .event_review_site.parser import parse
    from .event_review_site.resources import MAX_EXPANSION, Resources, reference
    from .event_review_site.tracing import FOLDERS
else:
    from export_event_review_site import launcher_bytes
    from event_review_site.model import validate_profile
    from event_review_site.parser import parse
    from event_review_site.resources import MAX_EXPANSION, Resources, reference
    from event_review_site.tracing import FOLDERS

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/export_event_review_site.py"
PREFIX = "window.EU5_EVENT_REVIEW_DATA = "


def write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8-sig")
    return path


class ParserTests(unittest.TestCase):
    def test_jomini(self):
        node, = parse('\ufeffx={ # }\n tag=A tag=B title="a # } \\" !" if={ x?=1 count>=2 y!=3 z<4 } }')
        self.assertEqual([x.value for x in node.all("tag")], ["A", "B"])
        self.assertEqual(node.get("title"), 'a # } " !')
        self.assertEqual(node.first("if").line, 2)
        self.assertEqual([c.op for c in node.first("if").children], ["?=", ">=", "!=", "<"])
        for bad in ("x={ y={ }", "}", 'key="unterminated', 'x='):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "input:1:"):
                parse(bad, "input")


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        self.mod = self.ws / "src/stable"
        self.base = self.ws / "vanilla"
        self.out = self.ws / "dist"

    def run_cli(self, *args, fail=False):
        result = subprocess.run([sys.executable, "-B", CLI, "--out", self.out, *args], cwd=self.ws,
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode == 0, not fail, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if fail:
            return result.stderr
        body = (self.out / "data.js").read_text(encoding="utf-8")
        self.assertTrue(body.startswith(PREFIX))
        return json.loads(body.removeprefix(PREFIX).removesuffix(";\n"))

    def scripts(self):
        write(self.mod / "in_game/events/a.txt", """namespace = guild
guild.1 = {
 title = start_t desc = { triggered_desc = { trigger = { has_ports = yes } text = intro } }
 type = country_event trigger = { qualified = yes var:fame >= 2 var:level_2 > 3 }
 immediate = { add_gold = prize }
 option = {
   name = agree historical_option = yes trigger = { is_human = yes }
   ai_chance = { base = 60 modifier = { factor = 2 at_war = yes } }
   if = { limit = { has_ports = yes } relay = yes }
   add_country_modifier = { name = guild_bonus years = 5 }
   remove_location_modifier = modifier:guild_bonus
   construct_building = { building_type = building_type:hall }
   grant_estate_privilege = estate_privilege:charter
   revoke_estate_privilege = charter
   lock_estate_privilege_effect = { type = charter }
   add_law = law:code_law add_policy = policy:free_trade
   add_temporary_demand = { type = demand:timber }
   unlock_advance_effect = { type = ledger }
   unlock_government_reform_effect = { type = council }
   unlock_cabinet_action_effect = { type = convene }
   unlock_parliament_issue_effect = { type = vote }
 }
 after = { hidden_effect = { ruler = { trigger_event_non_silently = { id = finale.2 days = 2 } } } }
}""")
        write(self.mod / "in_game/events/sub/b.txt", """namespace = finale
finale.2 = {
 title = end_t hidden = yes
 dynamic_historical_event = { tag = AAA tag = BBB from = 1400 to = 1500 monthly_chance = 3 }
 option = { name = decline trigger_event = guild.1 }
}
finale.3 = { title = missing }""")
        write(self.mod / "in_game/common/scripted_effects/a.txt", "relay = { inner = yes }")
        write(self.mod / "main_menu/common/scripted_effects/b.txt",
              "inner = { relay = yes trigger_event_silently = { id = finale.2 months = 2 } }")
        write(self.mod / "main_menu/common/on_action/actions.txt", """
pulse = { on_actions = { ticket } }
ticket = { events = { guild.1 }
           random_events = { 10 = guild.1 90 = 0 } }
another = { first_valid = { guild.1 } }""")
        write(self.mod / "in_game/common/on_action/bad.txt", "irrelevant = {")
        for i, folder in enumerate(("generic_actions", "situations", "international_organizations", "decisions",
                                    "parliament_issues", "missions", "disasters")):
            part = "main_menu" if i % 2 else "in_game"
            action = ("relay = yes", "trigger_event_silently = finale.2",
                      "trigger_event_non_silently = finale.2", "trigger_event = { id = finale.2 }")[i % 4]
            write(self.mod / part / "common" / folder / "x.txt",
                  f"entry_{i} = {{ trigger = {{ has_ports = yes }} effect = {{ {action} }} }}")
        write(self.mod / "main_menu/common/script_values/a.txt", "prize = 42")
        write(self.base / "in_game/common/script_values/a.txt", "prize = 10\nrate = { value = 0.1 }")
        write(self.mod / "main_menu/common/static_modifiers/a.txt", "guild_bonus = { power = rate }")
        write(self.base / "in_game/common/laws/law.txt", "code_law = { free_trade = { years = 3 } }")
        names = dict(building_types="hall", estate_privileges="charter", goods_demand="timber",
                     advances="ledger", government_reforms="council", cabinet_actions="convene",
                     parliament_issues="vote")
        for folder, name in names.items():
            write(self.mod / "in_game/common" / folder / "d.txt", name+" = { modifier = { cost = rate } }")
        for lang in ("simp_chinese", "english"):
            loc = Path("main_menu/localization") / lang / "a.yml"
            labels = ["agree", "end_t", "decline", "code_law", "free_trade", "STATIC_MODIFIER_NAME_guild_bonus",
                      *names.values()]
            write(self.base / loc, f'l_{lang}:\n start_t: "old"\n alias: "$city$"\n intro: "Visit [port|e]"\n'
                  ' game_concept_port: "Harbour"\n game_concept_unused: "Unused"\n' +
                  "".join(f' {k}: "{k.upper()}"\n' for k in labels))
            write(self.mod / loc, f'l_{lang}:\n start_t:0 "$alias$"\n city: "New City"\n')
        profile = write(self.ws / "profile.yml", """site_id: guild-scripts
title: {zh: 行会记录, en: Guild Records}
categories:
  - {id: last, zh: 终章, en: Finale, namespace: finale, order: 2}
  - {id: opening, zh: 开端, en: Start, match: {file: 'a.txt$'}, order: 1}
facets:
  - id: stage
    label: {zh: 阶段, en: Stage}
    values:
      - {id: setup, zh: 筹备, en: Prep, match: {namespace: guild}, color: '#d79468'}
      - {id: close, zh: 收尾, en: Closure, match: {namespace: finale}}
terms:
  qualified: {zh: 具备资格, en: Qualified}
variable_labels:
  fame: {zh: 名望, en: Fame}
metric_rules:
  - {pattern: 'level_(\\d+)', zh: '等级{0}', en: 'Level {0}'}
ignore_missing_sources: [finale.3]
""")
        self.script_args = ["--mod-root", self.ws, "--base-ref", self.base]
        return [*self.script_args, "--profile", profile]

    def test_source_graph_and_resources(self):
        args = self.scripts()
        data = self.run_cli(*args)
        a, b, orphan = data["events"]
        self.assertEqual(data["meta"]["site_id"], "guild-scripts")
        self.assertEqual(data["meta"]["title"]["zh"], "行会记录")
        self.assertEqual([c["id"] for c in data["meta"]["categories"]], ["opening", "last"])
        self.assertEqual(a["facets"], {"stage": ["setup"]})
        self.assertEqual([c["zh"] for c in a["conditions"]], ["具备资格", "名望 >= 2", "等级2 > 3"])
        self.assertEqual(a["source_file"], "src/stable/in_game/events/a.txt")
        self.assertEqual(a["line_number"], 2)
        self.assertEqual(a["title"]["en"], "New City")
        self.assertEqual(a["desc"][0]["text"]["zh"], "Visit [port|e]")
        self.assertEqual(list(data["concepts"]), ["port"])
        self.assertEqual(a["immediate_effects"][0]["amount"], "42")
        self.assertEqual(a["options"][0]["effects"][0]["follow_up"], ["finale.2"])
        self.assertEqual(a["after_effects"][0]["follow_up"], ["finale.2"])
        self.assertEqual(data["definitions"]["guild_bonus"]["constants"], {"rate": "0.1"})
        self.assertEqual({d["kind"] for d in data["definitions"].values()},
                         {"modifier", "building", "estate_privilege", "law", "policy", "demand",
                          "advance", "government_reform", "cabinet_action", "parliament_issue"})
        self.assertEqual(b["dynamic_historical_event"]["tags"], ["AAA", "BBB"])
        self.assertEqual({s["kind"] for s in b["firing_sources"]},
                         {"generic_actions", "situations", "international_organizations", "decisions", "event",
                          "parliament_issues", "missions", "disasters", "dhe"})
        self.assertIn(["entry_0", "relay", "inner"], [s["chain"] for s in b["firing_sources"]])
        self.assertEqual(len(a["firing_sources"]), 4)
        weighted, = [s for s in a["firing_sources"] if "weight" in s]
        self.assertEqual((weighted["chain"], weighted["weight"], weighted["total_weight"]),
                         (["pulse", "ticket"], "10", 100))
        self.assertFalse(a["issues"] or b["issues"])
        self.assertTrue(orphan["issues"])
        self.assertNotIn("No firing source", str(orphan["issues"]))
        self.node("script")

    def export_events(self, body):
        write(self.mod / "in_game/events/a.txt", body)
        return self.run_cli("--mod-root", self.mod, "--base-ref", self.base)

    def test_dispatch_folders_predicates_and_duplicates(self):
        common = self.mod / "in_game/common"
        write(common / "scripted_effects/a.txt", "relay={ trigger_event=x.1 trigger_event=x.1 }")
        for folder in ("expedition_types", "scripted_guis", "building_types"):
            write(common / folder / "a.txt", "entry={ effect={ relay=yes relay=yes } }")
        write(common / "decisions/a.txt", """false_caller={
            trigger={ OR={ relay=yes } }
            effect={ if={ limit={ relay=yes trigger_event=x.1 } add_gold=5 } }
        }""")
        event, = self.export_events("x.1={ hidden=yes title=empty_text desc=empty_text option={ name=x.1.a } }")["events"]
        self.assertEqual(event["issues"], [])
        self.assertCountEqual([s["kind"] for s in event["firing_sources"]],
                              ["expedition_types", "scripted_guis", "building_types"])
        js = (self.out / "app.js").read_text(encoding="utf-8")
        for kind in set(FOLDERS) - {"events"} | {"event", "truncated", "dhe"}:
            self.assertRegex(js, rf"\b{kind}:\[")

    def test_diamond_and_fan_in(self):
        helpers = ["end={ trigger_event=x.1 }", "hub={ trigger_event=x.2 }"]
        prev = "end"
        for i in range(24):
            helpers.extend([f"left{i}={{ {prev}=yes }}", f"right{i}={{ {prev}=yes }}",
                            f"join{i}={{ left{i}=yes right{i}=yes }}"])
            prev = f"join{i}"
        helpers.extend(f"wonder{i}={{ hub=yes }}" for i in range(193))
        write(self.mod / "in_game/common/scripted_effects/a.txt", "\n".join(helpers))
        events = self.export_events("x.1={} x.2={}")["events"]
        for event, total, cap in zip(events, (2**24, 193), (6, 20)):
            *paths, folded = event["firing_sources"]
            self.assertEqual(len(paths), cap)
            self.assertEqual(len({tuple(s["chain"]) for s in paths}), cap)
            self.assertEqual(folded["kind"], "truncated")
            self.assertEqual(folded["label"]["en"], f"{total-cap} additional dispatch paths omitted")
            self.assertEqual(folded["chain"], [])

    def test_closed_cycle(self):
        write(self.mod / "in_game/common/scripted_effects/a.txt", "A={ B=yes } B={ A=yes trigger_event=x.1 }")
        event, = self.export_events("x.1={}")["events"]
        source, = event["firing_sources"]
        self.assertTrue(source["cycle"])
        self.assertEqual(source["chain"], ["A", "B"])
        self.assertFalse(event["issues"])

    def test_on_action_variants_and_delays(self):
        write(self.mod / "in_game/common/on_action/a.txt", """
        pulse={ random_on_action={ 5=ticket 15=0 } fallback=backup }
        ticket={ events={ x.1 delay={ months={ 0 36 } } x.2 x.3 delay={ days=1 } x.4 } }
        backup={ fallback={ last } }
        last={ random_events={ delay={ weeks={ 2 4 } } 50=x.5 50=0 } }
        """)
        data = self.export_events("x.1={} x.2={} x.3={} x.4={} x.5={}")
        items = [e["firing_sources"][0] for e in data["events"]]
        self.assertEqual([s["delay"] for s in items],
                         [{}, {"months": "0–36"}, {"months": "0–36"}, {"days": "1"}, {"weeks": "2–4"}])
        self.assertEqual(items[0]["chain"], ["pulse", "ticket"])
        self.assertEqual((items[0]["weight"], items[0]["total_weight"]), ("5", 20))
        self.assertEqual(items[-1]["chain"], ["pulse", "backup", "last"])

    def test_injections_and_replacements(self):
        filename = "in_game/common/static_modifiers/a.txt"
        write(self.base / filename, "bonus={ power=2 } replace_me={ old=1 } create={ old=2 }")
        write(self.mod / filename, """TRY_INJECT:bonus={ income=3 }
        INJECT:bonus={ speed=4 }
        INJECT:replace_me={ extra=5 }
        REPLACE:replace_me={ fresh=6 }
        REPLACE_OR_CREATE:create={ fresh=7 }""")
        defs = self.export_events("""x.1={ immediate={
            add_country_modifier=bonus add_country_modifier=replace_me add_country_modifier=create
        } }""")["definitions"]
        bonus = defs["bonus"]
        self.assertEqual(bonus["stats"], ["power=2", "income=3", "speed=4"])
        self.assertEqual([s["op_kind"] for s in bonus["sources"]], ["base", "TRY_INJECT", "INJECT"])
        self.assertIn("vanilla/" + filename + ":1", bonus["raw"])
        self.assertIn(filename + ":2", bonus["raw"])
        for k, op in (("replace_me", "REPLACE"), ("create", "REPLACE_OR_CREATE")):
            self.assertEqual(defs[k]["op_kind"], op)
            self.assertEqual(len(defs[k]["stats"]), 1)
            self.assertNotRegex(defs[k]["raw"], "old|extra")

    def test_shadowed_constants_and_dynamic_targets(self):
        filename = "in_game/common/script_values/a.txt"
        write(self.base / filename, "cost=99")
        write(self.mod / filename, "cost={ value=3 multiply=var:count }")
        event, = self.export_events("""x.1={ dynamic_historical_event={}
            immediate={ add_gold=cost construct_building={ type=local_var:hall }
                        construct_building={ type=global_variable_map(tiles|root) } }
        }""")["events"]
        self.assertEqual(event["immediate_effects"][0]["amount"], "cost")
        self.assertFalse(event["issues"])
        for expr in ("root.hall", "this.type", "prev.building", "global_var:b", "$PARAM$", "scope:x", "var:b",
                     "prev", "root", "this", "variable_map(a|b)"):
            self.assertIsNone(reference(parse(f"construct_building={{ type={expr} }}")[0]), expr)

    def test_shared_helper_and_definition_diagnostics(self):
        write(self.mod / "in_game/common/scripted_effects/a.txt",
              "large={\n#" + "x"*15000 + "\nadd_country_modifier=missing construct_building=hall\n}")
        write(self.mod / "in_game/common/building_types/a.txt", "hall={ on_built={ add_law=absent } }")
        data = self.export_events("""
            x.1={ dynamic_historical_event={} immediate={ large=yes } }
            x.2={ dynamic_historical_event={} after={ large=yes } }
            x.3={ dynamic_historical_event={} after={ construct_building=hall } }""")
        helper = data["scripts"]["large"]
        self.assertLess(len(helper["raw"]), 8200)
        self.assertIn("\n# ... truncated (", helper["raw"])
        self.assertIn("scripted_effects/a.txt:1)", helper["raw"])
        a, b, c = data["events"]
        self.assertEqual(a["issues"], b["issues"])
        self.assertEqual(helper["issues"], a["issues"])
        self.assertIn("Missing modifier: missing", b["issues"])
        self.assertIn("Missing law: absent", b["issues"])
        self.assertIn("Missing law: absent", c["issues"])
        self.assertNotIn("Missing modifier: missing", c["issues"])

    def test_alias_budget_and_cache(self):
        resources = Resources(self.mod, self.base)
        for lang in ("zh", "en"):
            resources.loc[lang]["v0"] = lang
            for i in range(1, 36):
                resources.loc[lang][f"v{i}"] = f"$v{i-1}$" * 2
        with patch.object(resources, "lookup", wraps=resources.lookup) as lookup:
            result = resources.localized("v35")
            self.assertLess(lookup.call_count, 90)
            lookup.reset_mock()
            resources.issues.clear()
            self.assertEqual(resources.localized("v35"), result)
            self.assertLessEqual(lookup.call_count, 2)
        self.assertIn("expansion truncated", str(resources.issues))
        self.assertEqual(len(resources.issues), 2)
        for lang in ("zh", "en"):
            self.assertEqual(result[lang], lang * (MAX_EXPANSION // 2))

    def test_tooltip_context_and_vanilla(self):
        for lang in ("english", "simp_chinese"):
            write(self.base / f"main_menu/localization/{lang}/a.yml",
                  ' tip: "Read this"\n add_gold_tt: "Gold $VALUE$"\n ADD_PRESTIGE_GLOBAL: "Gain $VALUE$"\n')
        event, = self.export_events("""x.1={ dynamic_historical_event={}
            immediate={ custom_tooltip=tip add_gold=8 }
            after={ custom_tooltip=tip }
            option={ trigger={ custom_tooltip=predicate }
                     custom_tooltip={ text=tip subject=root add_prestige=5 } }
        }""")["events"]
        self.assertFalse(event["issues"])
        self.assertEqual([f["summary"]["en"] for f in event["immediate_effects"]], ["Read this", "Gold 8"])
        self.assertEqual(event["after_effects"][0]["summary"]["zh"], "Read this")
        choice, = event["options"]
        self.assertEqual([t["key"] for t in choice["custom_tooltips"]], ["tip"])
        effect, = choice["effects"]
        self.assertEqual(effect["summary"]["en"], "Gain 5")

    def test_deep_and_alternatively_guarded_helpers(self):
        write(self.mod / "in_game/common/scripted_effects/a.txt",
              "\n".join(f"h{i}={{ h{i+1}=yes }}" for i in range(1100)) + """
              h1100={ if={ limit={ a=yes } shared=yes } if={ limit={ b=yes } shared=yes } }
              shared={ add_country_modifier=missing h0=yes }""")
        event, = self.export_events("x.1={ immediate={ h0=yes } }")["events"]
        effect, = event["immediate_effects"]
        self.assertEqual([r["guards"] for r in effect["refs"]], [["limit={ a=yes }"], ["limit={ b=yes }"]])

    def test_selectors_and_check(self):
        self.scripts()
        data = self.run_cli(*self.script_args, "--all")
        self.assertEqual(self.run_cli(*self.script_args, "--events", "**/*.txt"), data)
        self.assertEqual([e["category"] for e in data["events"]], ["guild", "dhe", "finale"])
        self.assertIn("No firing source", str(data["issues"]))
        args = ["--mod-root", self.ws / "src", "--events", "sub/*.txt", "--events", "in_game/events/a.txt",
                "--namespace", "finale", "--namespace", "guild", "--match", "^FINALE\\.2$",
                "--base-ref", self.base, "--launcher", "launch.cmd"]
        data = self.run_cli(*args)
        b, = data["events"]
        self.assertEqual(b["id"], "finale.2")
        self.assertIn("event", {s["kind"] for s in b["firing_sources"]})
        self.assertIn(r'%~dp0dist\index.html', (self.ws / "launch.cmd").read_text())
        self.run_cli(*args, "--check")
        for name in ("style.css", "data.js"):
            target = self.out / name
            original = target.read_bytes()
            target.write_bytes(b"stale")
            self.assertIn(name, self.run_cli(*args, "--check", fail=True))
            self.assertEqual(target.read_bytes(), b"stale")
            target.write_bytes(original)
        self.run_cli("--mod-root", self.mod, "--workspace-root", self.ws, "--base-ref", self.base,
                     "--events", "src/stable/in_game/events/a.txt", "--namespace", "guild")

    def test_localization_cycle(self):
        self.scripts()
        write(self.mod / "main_menu/localization/english/z.yml", ' city: "$cycle$"\n cycle: "$city$"')
        self.assertIn("Recursive localization", str(self.run_cli(*self.script_args)["issues"]))

    def test_drafts(self):
        simple = write(self.ws / "short.yaml", """meta:
  title: 港口风云
events:
  - id: guild.1
    title: 第一份提议
    desc: 保留港口税收
    options:
      - name: 认可
        effects: [增加威望]
""")
        data = self.run_cli("--draft", simple)
        self.assertEqual(data["events"][0]["title"], {"zh": "第一份提议"})
        self.node("simple")
        rich = write(self.ws / "rich.json", json.dumps({
            "meta": {"site_id": "guild-draft", "title": {"zh": "议事录", "en": "Minutes"},
                     "design_notes": "评估成本", "categories": {"opening": "开端"},
                     "facets": [{"id": "stage", "label": {"zh": "阶段", "en": "Stage"},
                                 "values": [{"id": "setup", "zh": "筹备", "en": "Prep", "color": "#d79468"}]}]},
            "definitions": {"hall": {"kind": "building", "name": "议事厅", "stats": ["每年 +5"]}},
            "events": [{"id": "guild.1", "title": {"zh": "开埠", "en": "Port"}, "category": "opening",
                        "design_intent": "引导抉择", "tags": {"stage": "setup", "region": "west"},
                        "descriptions": [{"text": {"zh": "[port]兴起", "en": "A [port]"}, "condition": "沿海"}],
                        "immediate": ["准备"], "after_effects": [{"summary": "结束", "refs": ["coin"]}],
                        "firing_sources": ["开局", {"label": "脉冲", "weight": 2, "total_weight": 10,
                                                  "conditions": ["沿海"], "delay": {"days": 2}}],
                        "options": [{"name": "批准", "condition": "有钱", "historical_option": True,
                                     "tooltips": ["说明"], "design_note": "测试数值",
                                     "ai": {"base": 60, "factors": ["财富 +5"], "note": "偏好"},
                                     "effects": [{"summary": "建造", "detail": "耗时", "duration": "三年",
                                                  "context": ["首都"], "refs": ["hall"], "follow_up": "finale.2"}]}]}]}))
        more = write(self.ws / "more.yml", """concepts: {port: {zh: 海港, en: Harbour}}
definitions: {coin: {kind: modifier, name: 金币}}
events:
  - id: finale.2
    title: 终局
    category: close
    facets: {stage: close}
    flags: [hidden]
    dhe: {tags: [AAA], from: 1430}
    options: [{name: 接受, ai: 0}]
  - id: other
    title: 尾声
    tags: [短篇, 过渡]
""")
        args = ["--draft", rich, "--draft", more]
        data = self.run_cli(*args)
        self.assertEqual(len(data["events"]), 3)
        self.assertFalse(data["issues"])
        self.assertEqual(set(data["definitions"]), {"coin", "hall"})
        self.assertEqual(data["events"][1]["options"][0]["ai"]["base"], 0)
        self.assertEqual([c["id"] for c in data["meta"]["categories"]], ["opening", "close", "draft"])
        self.assertEqual(data["meta"]["facets"][0]["values"][1]["color"], "#88c39b")
        self.assertEqual(data["events"][2]["facets"]["tags"], ["短篇", "过渡"])
        self.run_cli(*args, "--check")
        self.node("draft")

    def test_import_and_launcher(self):
        subprocess.run([sys.executable, "-B", "-c", "import scripts.export_event_review_site"],
                       cwd=ROOT, check=True)
        index = self.ws / "审阅!100%" / "index.html"
        launcher = self.ws / "启动.cmd"
        preamble = '@echo off\r\nsetlocal disabledelayedexpansion\r\nchcp 65001 >nul\r\nstart "" "'
        self.assertEqual(launcher_bytes(index, launcher).decode(), preamble + '%~dp0审阅!100%%\\index.html"\r\n')
        with patch("os.path.relpath", side_effect=ValueError("different drives")):
            absolute = str(index.resolve()).replace("/", "\\").replace("%", "%%")
            self.assertEqual(launcher_bytes(index, launcher).decode(), preamble + absolute + '"\r\n')

    def test_bad_profiles(self):
        for bad in ({"metric_rules": {}}, {"metric_rules": ["bad"]}, {"metric_rules": [{}]},
                    {"metric_rules": [{"pattern": "foo", "label": 3}]}, {"terms": []}, {"variable_labels": 4},
                    {"categories": "bad"}, {"categories": [{}]}, {"facets": [1]},
                    {"facets": [{"id": "test", "values": "bad"}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_profile(bad)
        draft = write(self.ws / "d.yml", "events: [{id: one}]")
        profile = write(self.ws / "p.yml", "metric_rules: nope")
        self.assertIn("metric_rules", self.run_cli("--draft", draft, "--profile", profile, fail=True))

    def test_draft_conditions_and_review_storage(self):
        draft = write(self.ws / "edge.json", json.dumps({
            "meta": {"title": "Site\nHeading", "categories": {"a": "Cat\nName"},
                     "facets": [{"id": "tag", "label": "Tag\nLabel", "values": {"x": "Tag\nValue"}}]},
            "events": [{"id": "id-only", "category": "a", "facets": {"tag": "x"},
                        "firing_sources": [{"conditions": ["Ready"], "delay": 0}, {"kind": "constructor"}],
                        "options": [{"trigger": ["first", {"zh": "第二", "en": "second"}]},
                                    {"trigger": 0, "condition": "bad"}, {"condition": False}]},
                       {"id": "a`b\nc", "title": "Title\r\nLine", "source_file": "`p``ath\nfile`"}]}))
        data = self.run_cli("--draft", draft)
        a, b, c = data["events"][0]["options"]
        self.assertEqual(a["trigger"], {"en": "first\nsecond", "zh": "first\n第二"})
        self.assertEqual(b["trigger"], {"en": "0"})
        self.assertEqual(c["trigger"], {"en": "False"})
        self.node("edge")

    def test_errors_and_overrides(self):
        path = self.ws / "bad.yaml"
        for bad in ("events: [", "events: {}", "events: [{}]", "events: [{id: 4}]",
                    "events: [{id: x, options: a}]", "events: [{id: x}, {id: x}]"):
            self.run_cli("--draft", write(path, bad), fail=True)
        self.assertFalse(self.out.exists())
        write(path, "meta: {review_statuses: [Pending, Done]}\nevents: [{id: one, title: First}]")
        args = ["--draft", path, "--title", "第一", "--title-en", "First", "--subtitle", "介绍", "--site-id", "one"]
        data = self.run_cli(*args, "--json-only")
        self.assertEqual([p.name for p in self.out.iterdir()], ["data.js"])
        self.assertEqual(data["meta"]["title"], {"zh": "第一", "en": "First"})
        self.assertEqual(len(data["meta"]["review_statuses"]), 2)
        self.run_cli(*args)
        self.node("english")

    def node(self, mode):
        for path in self.out.iterdir():
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?i)https?://|\bfetch\s*\(|@import|XMLHttpRequest")
        html = (self.out / "index.html").read_text(encoding="utf-8")
        css = (self.out / "style.css").read_text(encoding="utf-8")
        self.assertLess(html.index("data.js"), html.index("app.js"))
        for path in re.findall(r'(?:src|href)="([^"]+)"', html) + re.findall(r'url\("([^"]+)"\)', css):
            self.assertTrue((self.out / path).is_file() and not path.startswith("//"), path)
        self.assertTrue(ElementTree.parse(self.out / "ornament.svg").getroot().tag.endswith("}svg"))
        for filename in ("app.js", "data.js"):
            subprocess.run(["node", "--check", filename], cwd=self.out, check=True)
        subprocess.run(["node", "-", mode], cwd=self.out, input=HARNESS, encoding="utf-8", check=True)


HARNESS = r"""
const assert = require("node:assert/strict"), fs=require("node:fs"), vm=require("node:vm");
const mode=process.argv[2], store={};
function openSite(site,failWrite=false){
  const elements={}, listeners={}, timers=new Map();
  let markdown, name, writes=0, nextTimer=0, redraws=0;
  elements["#list"]={set innerHTML(html){this.content=html;redraws++;},get innerHTML(){return this.content;}};
  const document={
    documentElement:{}, body:{append(){}},
    createElement(){return {click(){name=this.download;},remove(){}};},
    querySelector(s){return elements[s] ||= {value:"",setAttribute(){}};},
    querySelectorAll(){return [];},
    addEventListener(type,fn){listeners[type]=fn;}
  };
  const ctx=vm.createContext({
    document,window:{},setTimeout(fn){timers.set(++nextTimer,fn);return nextTimer;},
    clearTimeout(id){timers.delete(id);},matchMedia:()=>({matches:false}),Blob,
    URL:{createObjectURL(blob){markdown=blob;return "blob:local";},revokeObjectURL(){}},
    localStorage:{getItem:k=>store[k]??null,setItem(k,v){writes++;if(failWrite)throw Error();store[k]=v;}}
  });
  const run=s=>vm.runInContext(s,ctx);
  run(fs.readFileSync("data.js","utf8"));
  if(site)ctx.window.EU5_EVENT_REVIEW_DATA.meta.site_id=site;
  run(fs.readFileSync("app.js","utf8"));
  const click=(act,v="")=>listeners.click({target:{closest:()=>({dataset:{act,v:String(v)}})}});
  const input=(id,value)=>{
    if(id==="query")elements["#query"].value=value;
    listeners.input({target:{id,value,matches:s=>s===id}});
  };
  return {run,click,input,listeners,html:s=>elements[s].innerHTML,exported:()=>[name,markdown],
          timers,writes:()=>writes,redraws:()=>redraws};
}
const {run,click,input,listeners,html,exported,timers,writes,redraws}=openSite();
const article=()=>html("article"), ids=()=>run('results.map(e=>e.id).join(",")');
assert.equal(run("lang"),["english","edge"].includes(mode)?"en":"zh");
for(const lang of ["zh","en","both"]){
  click("lang",lang);
  for(const e of run("events")){
    click("choose",e.id);
    assert.ok(article().includes(e.id));
    assert.equal((article().match(/class="choice"/g)||[]).length,e.options.length);
    assert.doesNotMatch(article(),/undefined|null:|\[object Object\]/);
  }
  click("view","table");
  assert.equal((html("#overview").match(/<tr data-act/g)||[]).length,run("events.length"));
  assert.equal((html("#overview").match(/<th>/g)||[]).length,run("facets.length")?8:7);
  click("sort",3);
  click("jump",run("events[0].id"));
}
if(mode==="edge"){
  click("lang","en");
  assert.match(article(),/Dispatch source · delay 0/);
  assert.match(article(),/constructor/);
  assert.match(article(),/first<br>second/);
  assert.equal(run("duration(null)"),"");
  assert.equal(run("duration(0)"),"0");
  assert.match(run('sourceName({kind:"scripted_effects",cycle:true})'),/Cycle/);
  assert.equal(run('sourceName({kind:"dhe",chain:["dynamic_historical_event"]})'),"Dynamic historical event");
  click("view","table");
  assert.match(html("#overview"),/<strong>id-only<\/strong>/);
  click("jump","id-only");
  const initial=redraws(), key=run("key");
  for(const text of ["x","xy","xyz"])input("textarea",text);
  assert.equal(timers.size,1);
  assert.equal(writes(),0);
  assert.equal(redraws(),initial);
  assert.equal(run('$("#list [aria-pressed=true] .note-mark").textContent'),"✎");
  assert.equal(Number(run('$("#marked").textContent')),1);
  [...timers.values()][0]();
  assert.equal(JSON.parse(store[key])["id-only"].note,"xyz");
  input("textarea"," ");
  assert.equal(run('$("#list [aria-pressed=true] .note-mark").textContent'),"");
  assert.equal(Number(run('$("#marked").textContent')),0);
  listeners.blur({target:{matches:s=>s==="textarea"}});
  assert.equal(JSON.parse(store[key])["id-only"].note," ");
  input("textarea","instant");
  click("export");
  assert.equal(JSON.parse(store[key])["id-only"].note,"instant");
  exported()[1].text().then(text=>assert.match(text,/> instant/));
  click("choose",run("events[1].id"));click("status",1);
  const report=run("report()");
  for(const text of ["# Site Heading","## id-only · `id-only`","## Title Line · ``a`b c``",
                     "Cat Name","Tag Label · Tag Value","- ``` `p``ath file` ```"])assert.ok(report.includes(text),report);
  store[key]=JSON.stringify({"id-only":{status:"0",note:42}});
  const invalid=openSite();
  assert.equal(invalid.run("marked().length"),0);
  assert.equal(invalid.run("review(events[0]).status"),0);
  store[key]="{broken";
  const corrupt=openSite();
  corrupt.input("textarea","recover me");corrupt.click("status",2);corrupt.click("export");
  assert.equal(store[key],"{broken");
  assert.equal(corrupt.writes(),0);
  assert.match(corrupt.run("report()"),/recover me/);
  assert.match(corrupt.html("footer"),/warn-persist.*Corrupt storage/);
  const blocked=openSite("blocked",true);
  blocked.click("status",1);
  assert.equal(blocked.run('$("#saved").className'),"warn-persist");
  assert.match(fs.readFileSync("style.css","utf8"),/#saved:not\(\.warn-persist\)\{display:none/);
}else if(mode==="simple" || mode==="english"){
  assert.equal(run('$("#cats").hidden && $("#facets").hidden'),true);
  assert.doesNotMatch(article(),/data-act="raw"|<details>|class="file"/);
  if(mode==="simple")assert.equal(article().split("第一份提议").length,2);
}else{
  click("lang","zh");
  assert.match(article(),/data-act="jump" data-v="finale.2"/);
  assert.match(article(),/class="definition"/);
  if(mode==="draft"){
    for(const text of ["评估成本","引导抉择","测试数值","财富 +5","海港","议事厅","每年 +5","脉冲","耗时"])
      assert.ok(article().includes(text),text);
    click("audit",6);assert.equal(ids(),"guild.1");click("reset");
    click("facet",'[1,"west"]');assert.equal(ids(),"guild.1");click("reset");
  }else{
    click("raw");assert.match(article(),/start_t/);click("raw");
    click("audit",6);assert.equal(ids(),"finale.3");click("reset");
  }
  for(const filter of [0,1,2,4]){
    click("audit",filter);
    assert.equal(ids(),filter===4?"finale.2":"guild.1");click("reset");
  }
  click("cats","opening");assert.equal(ids(),"guild.1");
  click("facet",'[0,"close"]');assert.equal(ids(),"");
  click("reset");click("facet",'[0,"setup"]');assert.equal(ids(),"guild.1");
  click("jump","finale.2");assert.equal(run("selected"),"finale.2");
  listeners.keydown({target:{matches:()=>false},key:"ArrowUp",preventDefault(){}});
  assert.equal(run("selected"),"guild.1");
  input("query",mode==="draft"?"议事厅":"STATIC_MODIFIER_NAME_guild_bonus");assert.equal(ids(),"guild.1");
  click("reset");
  input("textarea","unit test\nline 2");click("status",2);
  const site=run("meta.site_id"), key="eu5.eventReview."+site+".v1";
  assert.equal(JSON.parse(store[key])["guild.1"].status,2);
  assert.equal(openSite("other-site").run("marked().length"),0);
  assert.equal(openSite().run("marked().length"),1);
  click("audit",5);assert.equal(ids(),"guild.1");
  click("export");
  const [filename,blob]=exported(), report=run("report()");
  assert.ok(filename.startsWith(site+"-review-") && /\d{4}-\d\d-\d\d\.md$/.test(filename));
  assert.ok(report.startsWith("# "+run("meta.title.zh")));
  for(const text of ["数值待调","开端","阶段","筹备","> unit test\n> line 2"])assert.ok(report.includes(text),text);
  if(mode==="script")assert.ok(report.includes("src/stable/in_game/events/a.txt:2"));
  assert.doesNotMatch(report,/undefined/);
  blob.text().then(text=>assert.equal(text,report));
  click("status",1);assert.equal(ids(),"");
}
"""


if __name__ == "__main__":
    unittest.main(verbosity=2)
