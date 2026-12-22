"""Regression tests for explicit task routing and dual-root context merging."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import yaml

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("task_context_builder", SCRIPTS / "ai_context.py")
context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(context)

class TaskRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / "base"
        self.local = Path(self.tmp.name) / "local"
        for root in (self.base, self.local):
            folder = root / "docs/knowledge"
            (folder / "risk_cards").mkdir(parents=True)
            (folder / "anti_patterns.yaml").write_text("[]", encoding="utf-8")
        self.route = dict(id="performance", keywords=["性能", "计算复杂度", "操作次数", "performance", "complexity", "profiling"], card="performance.md", reason="analysis", required_check=dict(id="measure", message="Read performance card"))
        self.write(self.base, {"task_routes": [dict(id="shared", keywords=["shared"], card="shared.md")]})
        self.write(self.local, {"task_routes": [self.route], "domain_routes": [dict(self.route, path_prefixes=["scripts/solver.py"])]})
        (self.base / "docs/knowledge/risk_cards/shared.md").write_text("SHARED CARD", encoding="utf-8")
        (self.local / "docs/knowledge/risk_cards/performance.md").write_text("LOCAL CARD", encoding="utf-8")
        self.env = patch.dict(os.environ, {"EU5_MODDING_BASE": str(self.base)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.previous = context.REPO_ROOT
        context.configure_workspace(self.local)
        self.addCleanup(context.configure_workspace, self.previous)
        self.base_patch = patch.object(context, "BASE_ROOT", self.base)
        self.base_patch.start()
        self.addCleanup(self.base_patch.stop)

    def write(self, root, value):
        (root / "docs/knowledge/context_routes.yaml").write_text(yaml.safe_dump(value, allow_unicode=True), encoding="utf-8")

    def test_task_only_keywords_required_and_no_fake_files(self):
        for task in ("性能", "计算复杂度", "操作次数", "PERFORMANCE", "Complexity", "profiling"):
            with self.subTest(task=task):
                result = context.build_context([], task=task)
                self.assertEqual(result["files"], [])
                self.assertEqual(result["task"], task)
                self.assertEqual(len(result["cards"]), 1)
                self.assertEqual(result["alerts"][0]["severity"], "required")
                self.assertEqual(result["alerts"][0]["source"], "task")
                self.assertEqual(result["alerts"][0]["path"], "")
                self.assertEqual(result["task_routes"][0]["origin"], "local")

    def test_negative_and_empty_keywords_do_not_load_cards(self):
        self.route["keywords"].append("")
        self.write(self.local, {"task_routes": [self.route]})
        for task in ("", "perfect localization", "edit a title", "$(Remove-Item anything)"):
            with self.subTest(task=task):
                result = context.build_context([], task)
                self.assertEqual(result["cards"], [])
                self.assertEqual(result["domains"], [])
                self.assertEqual(result["alerts"], [])

    def test_task_and_files_deduplicate_and_legacy_call_works(self):
        result = context.build_context(["scripts/solver.py"], "性能")
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(len(result["alerts"]), 1)
        self.assertEqual(len(result["domains"]), 1)
        self.assertEqual(len(context.build_context(["scripts/solver.py"])["cards"]), 1)

    def test_two_roots_merge_with_card_ownership(self):
        result = context.build_context([], "shared 性能")
        self.assertEqual(len(result["cards"]), 2)
        self.assertEqual({row["origin"] for row in result["task_routes"]}, {"base", "local"})
        self.assertIn(".eu5-base/docs/knowledge/risk_cards/shared.md", {row["path"] for row in result["cards"]})

    def test_cli_task_only_json_full_and_files(self):
        for flags in (["--json"], ["--full"], ["--changed", "--json"], ["--files", "scripts/solver.py", "--json"]):
            result = subprocess.run([sys.executable, str(SCRIPTS / "ai_context.py"), "--workspace", str(self.local), "--task", "性能", *flags], capture_output=True, text=True, encoding="utf-8", check=True)
            if "--json" in flags:
                value = json.loads(result.stdout)
                self.assertEqual(len(value["cards"]), 1)
                self.assertEqual(value["alerts"][0]["id"], "measure")
            else:
                self.assertIn("LOCAL CARD", result.stdout)
                self.assertIn("source: task", result.stdout)


class EventReviewRoutingTests(unittest.TestCase):
    def test_review_tasks_route_to_handbook_and_event_checks(self):
        self.addCleanup(context.configure_workspace, context.REPO_ROOT)
        context.configure_workspace(SCRIPTS.parent)
        for task in ("打开事件图鉴", "事件展示", "事件设计", "事件审阅", "事件草案", "我想看事件",
                     "Event Review", "event design", "event catalogue", "event draft"):
            with self.subTest(task=task):
                result = context.build_context([], task)
                self.assertIn("event_review_site", {r["id"] for r in result["task_routes"]})
                self.assertIn("docs/guides/Event_Review_Site.md", {r["path"] for r in result["reads"]})
                self.assertIn("docs/knowledge/risk_cards/events.md", {r["path"] for r in result["cards"]})
        result = context.build_context([], "Review a building design")
        self.assertNotIn("event_review_site", {r["id"] for r in result["task_routes"]})


class SharedSecretProtocolRoutingTests(unittest.TestCase):
    def setUp(self):
        self.base = SCRIPTS.parent
        self.env = patch.dict(os.environ, {"EU5_MODDING_BASE": str(self.base)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.previous = context.REPO_ROOT
        context.configure_workspace(self.base)
        self.addCleanup(context.configure_workspace, self.previous)

    def test_workshop_files_trigger_secret_alert_card_and_antipattern(self):
        result = context.build_context(
            ["scripts/fetch_workshop_item.py", ".workshop/sol.json"]
        )
        alert_ids = {row["id"]: row for row in result["alerts"]}
        self.assertIn("secret_non_exposure_protocol", alert_ids)
        self.assertEqual(alert_ids["secret_non_exposure_protocol"]["severity"], "required")
        self.assertTrue(
            any(
                row["path"].endswith("docs/knowledge/risk_cards/secrets_and_workshop_api.md")
                for row in result["cards"]
            )
        )
        self.assertIn(
            "secret_or_api_key_exposure_in_commands_or_tracebacks",
            {row["id"] for row in result["anti_patterns"]},
        )

    def test_task_keywords_trigger_secret_protocol_alert(self):
        for task in ("STEAM_WEB_API_KEY", "更新创意工坊描述"):
            with self.subTest(task=task):
                result = context.build_context([], task=task)
                alert_ids = {row["id"]: row for row in result["alerts"]}
                self.assertIn("secret_non_exposure_protocol", alert_ids)
                self.assertEqual(
                    alert_ids["secret_non_exposure_protocol"]["severity"], "required"
                )
                self.assertTrue(
                    any(
                        row["path"].endswith(
                            "docs/knowledge/risk_cards/secrets_and_workshop_api.md"
                        )
                        for row in result["cards"]
                    )
                )

    def test_medieval_workshop_building_does_not_false_positive(self):
        result = context.build_context(
            ["src/stable/in_game/common/building_types/SOL_workshops.txt"]
        )
        self.assertNotIn("workshop_and_secrets", {row["id"] for row in result["domains"]})
        self.assertNotIn(
            "secret_non_exposure_protocol", {row["id"] for row in result["alerts"]}
        )

    def test_shared_protocol_files_exist_and_include_rules(self):
        required_files = [
            self.base / "CLAUDE.md",
            self.base / "AGENTS.md",
            self.base / "docs/guides/AI_Tool_Workflow_Prompt.md",
            self.base / "docs/guides/Workshop_Item_Fetch.md",
            self.base / "docs/knowledge/BRIEF.md",
            self.base / "docs/knowledge/risk_cards/secrets_and_workshop_api.md",
        ]
        for path in required_files:
            with self.subTest(path=str(path)):
                self.assertTrue(path.is_file(), f"Missing protocol file: {path}")
                text = path.read_text(encoding="utf-8")
                self.assertIn("STEAM_WEB_API_KEY", text)


if __name__ == "__main__":
    unittest.main()
