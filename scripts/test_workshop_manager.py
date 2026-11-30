#!/usr/bin/env python3
"""Offline regression suite for .eu5-base/scripts/workshop_manager.py."""

from __future__ import annotations

import contextlib
import ctypes as ct
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock
from unittest.mock import Mock

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_workshop_item as fwi  # noqa: E402
import update_workshop_tags as uwt  # noqa: E402
import workshop_manager as wm  # noqa: E402

ITEM_ID = 3698931463


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _api_entry(
    *,
    lang_id: int = 0,
    returned_lang_id: int | None = None,
    title: str = "Standard of Living",
    description: str = "[h1]SOL[/h1]\nRemote description",
    tags: list[str] | None = None,
    visibility: int = 0,
    creator: str = "42",
    app_id: int = wm.APP_ID,
    hcontent_file: str = "10001",
    hcontent_preview: str = "20002",
) -> dict:
    return {
        "response": {
            "publishedfiledetails": [
                {
                    "publishedfileid": str(ITEM_ID),
                    "result": 1,
                    "language": lang_id if returned_lang_id is None else returned_lang_id,
                    "consumer_appid": app_id,
                    "creator": creator,
                    "visibility": visibility,
                    "hcontent_file": hcontent_file,
                    "hcontent_preview": hcontent_preview,
                    "file_size": "512000",
                    "preview_file_size": "24000",
                    "revision": 12,
                    "revision_change_number": "12",
                    "title": title,
                    "file_description": description,
                    "time_updated": 1763510400,
                    "tags": [{"tag": t} for t in (tags if tags is not None else ["Economy", "Balance"])],
                }
            ]
        }
    }


class WorkshopManagerOfflineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.defs = self.root / "create_mod_tags.json"
        self.defs.write_text(
            json.dumps(
                {
                    "tags": [
                        {"SteamRef": "Balance"},
                        {"SteamRef": "Trade and Economics"},
                        {"SteamRef": "User Interface"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        self.metadata = self.root / "metadata.json"
        self.metadata.write_text(
            json.dumps(
                {
                    "game_id": "eu5",
                    "name": "Standard of Living",
                    "version": "261119",
                    "tags": ["Balance", "Trade and Economics"],
                }
            ),
            encoding="utf-8-sig",
        )
        self.thumb = self.root / "thumb.png"
        self.thumb.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)

    def _run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = wm.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_validate_byte_limits_crlf_nul_title_tags_and_thumbnail(self) -> None:
        ok_7999 = self.root / "ok_7999.txt"
        ok_7999.write_text("a" * 7999, encoding="utf-8", newline="\n")
        over_8000 = self.root / "over_8000.txt"
        over_8000.write_text("a" * 8000, encoding="utf-8", newline="\n")
        warn_7600 = self.root / "warn_7600.txt"
        warn_7600.write_text("a" * 7600, encoding="utf-8", newline="\n")
        crlf_border = self.root / "crlf_border.txt"
        crlf_border.write_bytes(b"a" * 7997 + b"\r\n\r\n")  # raw 8001, LF 7999
        nul_file = self.root / "nul.txt"
        nul_file.write_bytes(b"abc\x00def")

        spec_ok = wm.validate_spec(descriptions={"en": ok_7999}, definitions=self.defs)
        self.assertTrue(spec_ok["ok"])
        self.assertEqual(spec_ok["descriptions"]["english"]["utf8_bytes"], 7999)
        self.assertEqual(spec_ok["descriptions"]["english"]["remaining_bytes"], 0)

        spec_over = wm.validate_spec(descriptions={"en": over_8000}, definitions=self.defs)
        self.assertFalse(spec_over["ok"])
        self.assertTrue(any("exceeds" in e for e in spec_over["errors"]))

        spec_warn = wm.validate_spec(descriptions={"en": warn_7600}, definitions=self.defs)
        self.assertTrue(spec_warn["ok"])
        self.assertTrue(any("near the limit" in w for w in spec_warn["warnings"]))

        spec_crlf_lf = wm.validate_spec(descriptions={"en": crlf_border}, keep_crlf=False)
        self.assertTrue(spec_crlf_lf["ok"])
        spec_crlf_raw = wm.validate_spec(descriptions={"en": crlf_border}, keep_crlf=True)
        self.assertFalse(spec_crlf_raw["ok"])

        spec_nul = wm.validate_spec(descriptions={"en": nul_file})
        self.assertFalse(spec_nul["ok"])

        spec_bad_meta = wm.validate_spec(
            titles={"en": "x" * 129},
            tags_csv="Balance,NotARealTag",
            thumbnail_path=self.root / "missing.png",
            definitions=self.defs,
        )
        self.assertFalse(spec_bad_meta["ok"])
        self.assertGreaterEqual(len(spec_bad_meta["errors"]), 3)

        big_thumb = self.root / "big.png"
        big_thumb.write_bytes(b"x" * (wm.PREVIEW_MAX_BYTES + 1))
        spec_big_thumb = wm.validate_spec(thumbnail_path=big_thumb)
        self.assertFalse(spec_big_thumb["ok"])

        bad_ext_thumb = self.root / "thumb.webp"
        bad_ext_thumb.write_bytes(b"123")
        spec_ext_thumb = wm.validate_spec(thumbnail_path=bad_ext_thumb)
        self.assertFalse(spec_ext_thumb["ok"])

        rc_empty, _, err_empty = self._run_main(["validate"])
        self.assertEqual(rc_empty, 2)
        self.assertIn("Nothing to validate", err_empty)

    def test_bbcode_balance_warnings_and_strict_mode(self) -> None:
        good_file = self.root / "good.txt"
        good_file.write_text(
            "[h1]Title[/h1]\n[list][*]item[/list][hr][/hr]\n"
            "[noparse][b]unclosed literal[/noparse][code][i]x[/code]",
            encoding="utf-8",
        )
        self.assertEqual(wm.check_bbcode_balance(good_file.read_text(encoding="utf-8")), [])

        bad_file = self.root / "bad.txt"
        bad_file.write_text("[b]bold [i]italic[/b]", encoding="utf-8")
        spec_warn = wm.validate_spec(descriptions={"zh": bad_file}, strict_bbcode=False)
        self.assertTrue(spec_warn["ok"])
        self.assertTrue(any("BBCode [schinese]" in w for w in spec_warn["warnings"]))

        spec_strict = wm.validate_spec(descriptions={"zh": bad_file}, strict_bbcode=True)
        self.assertFalse(spec_strict["ok"])
        self.assertTrue(any("BBCode [schinese]" in e for e in spec_strict["errors"]))

    def test_status_pull_diff_and_error_redaction(self) -> None:
        remote_texts = {
            "0": ("Standard of Living", "[h1]EN[/h1]\nLine 1\nLine 2"),
            "6": ("Standard of Living - 生活水平", "[h1]ZH[/h1]\n第一行\n第二行"),
        }

        def fake_opener(request, timeout=30.0):
            qs = dict(
                k.split("=", 1)
                for k in request.full_url.split("?", 1)[1].split("&")
            )
            lang_id = qs["language"]
            title, desc = remote_texts[lang_id]
            return _FakeResponse(
                _api_entry(
                    lang_id=int(lang_id),
                    returned_lang_id=int(lang_id) if lang_id == "0" else 0,
                    title=title,
                    description=desc,
                    tags=["Balance", "Trade and Economics"],
                )
            )

        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=fake_opener),
        ):
            rc_status, out_status, _ = self._run_main(["status", "--item-id", str(ITEM_ID)])
            self.assertEqual(rc_status, 0)
            self.assertIn("Revision: 12", out_status)
            self.assertIn("[schinese]", out_status)
            self.assertIn("localization missing/fallback", out_status)

            out_dir = self.root / "pulled"
            manifest = self.root / "pull_manifest.json"
            rc_pull, _, _ = self._run_main(
                [
                    "pull",
                    "--item-id",
                    str(ITEM_ID),
                    "--out-dir",
                    str(out_dir),
                    "--lang",
                    "en,zh",
                    "--manifest-out",
                    str(manifest),
                ]
            )
            self.assertEqual(rc_pull, 0)
            en_bytes = (out_dir / "english.bbcode").read_bytes()
            self.assertFalse(en_bytes.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(en_bytes.decode("utf-8"), remote_texts["0"][1])
            self.assertTrue(manifest.is_file())

            # Identical content except CRLF should be UNCHANGED in diff
            local_en = self.root / "local_en.txt"
            local_en.write_bytes((remote_texts["0"][1] + "\r\n").replace("\n", "\r\n").encode("utf-8"))
            # Diff compares normalized line-endings cleanly
            local_en.write_text(remote_texts["0"][1], encoding="utf-8", newline="\n")
            rc_same, out_same, _ = self._run_main(
                ["diff", "--item-id", str(ITEM_ID), "--desc", f"en={local_en}", "--exit-code"]
            )
            self.assertEqual(rc_same, 0)
            self.assertIn("[DESC english] UNCHANGED", out_same)

            local_en.write_text("[h1]EN[/h1]\nLine 1 modified", encoding="utf-8")
            rc_diff, out_diff, _ = self._run_main(
                ["diff", "--item-id", str(ITEM_ID), "--desc", f"en={local_en}", "--exit-code"]
            )
            self.assertEqual(rc_diff, 1)
            self.assertIn("CHANGED", out_diff)
            self.assertIn("+Line 1 modified", out_diff)

        # Redaction on HTTP errors
        secret = "SECRET_MGR_KEY+999"

        def failing_opener(request, timeout=30.0):
            raise urllib.error.HTTPError(
                request.full_url,
                403,
                f"Forbidden ?key={secret}",
                None,  # type: ignore[arg-type]
                None,
            )

        with (
            mock.patch.object(fwi, "read_api_key", return_value=secret),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=failing_opener),
        ):
            rc_err, out_err, stderr_err = self._run_main(["status", "--item-id", str(ITEM_ID)])
            self.assertEqual(rc_err, 2)
            self.assertNotIn(secret, out_err + stderr_err)
            self.assertIn("<REDACTED>", stderr_err)

    def test_update_offline_preview_and_check_only(self) -> None:
        desc_zh = self.root / "zh.txt"
        desc_zh.write_text("[h1]新描述[/h1]", encoding="utf-8")

        with (
            mock.patch.object(wm, "WorkshopSteamClient") as client_cls,
            mock.patch.object(fwi.urllib.request, "urlopen") as urlopen_mock,
        ):
            rc, out, _ = self._run_main(
                ["update", "--item-id", str(ITEM_ID), "--desc", f"zh={desc_zh}"]
            )
            self.assertEqual(rc, 0)
            client_cls.assert_not_called()
            urlopen_mock.assert_not_called()
            self.assertIn("Offline preview only", out)
            self.assertIn("[schinese] call: description | untouched: title, tags, visibility, thumbnail, content", out)
            self.assertIn("auto-preserves existing remote localized sibling field", out)

        def ok_opener(request, timeout=30.0):
            qs = dict(k.split("=", 1) for k in request.full_url.split("?", 1)[1].split("&"))
            return _FakeResponse(_api_entry(lang_id=int(qs["language"]), creator="42"))

        fake_client = Mock(account_id=999)
        fake_ctx = mock.MagicMock()
        fake_ctx.__enter__.return_value = fake_client
        fake_ctx.__exit__.return_value = False

        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=ok_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            mock.patch.object(wm, "WorkshopSteamClient", return_value=fake_ctx),
        ):
            rc_chk, out_chk, _ = self._run_main(
                ["update", "--item-id", str(ITEM_ID), "--desc", f"zh={desc_zh}", "--check"]
            )
            self.assertEqual(rc_chk, 0)
            self.assertIn("Logged-in Steam account owns item: no", out_chk)
            fake_client.submit_transaction.assert_not_called()

    def test_update_apply_guards_desc_only_and_combined(self) -> None:
        desc_en = self.root / "en.txt"
        desc_zh = self.root / "zh.txt"
        desc_en.write_text("[h1]EN OLD[/h1]", encoding="utf-8")
        desc_zh.write_text("[h1]ZH NEW[/h1]", encoding="utf-8")

        remote_state = {
            "0": {"title": "SOL", "desc": "[h1]EN OLD[/h1]", "tags": ["Balance"], "vis": 0, "ret": 0, "app": wm.APP_ID, "creator": "42"},
            "6": {"title": "SOL ZH", "desc": "[h1]ZH OLD[/h1]", "tags": ["Balance"], "vis": 0, "ret": 6, "app": wm.APP_ID, "creator": "42"},
        }

        def dynamic_opener(request, timeout=30.0):
            qs = dict(k.split("=", 1) for k in request.full_url.split("?", 1)[1].split("&"))
            st = remote_state[qs["language"]]
            return _FakeResponse(
                _api_entry(
                    lang_id=int(qs["language"]),
                    returned_lang_id=st["ret"],
                    title=st["title"],
                    description=st["desc"],
                    tags=st["tags"],
                    visibility=st["vis"],
                    creator=st["creator"],
                    app_id=st["app"],
                )
            )

        # 1. Wrong owner fails cleanly before any submit_transaction
        non_owner_client = Mock(account_id=777)
        ctx_non_owner = mock.MagicMock()
        ctx_non_owner.__enter__.return_value = non_owner_client
        ctx_non_owner.__exit__.return_value = False
        ns_apply = wm.build_parser().parse_args(
            ["update", "--item-id", str(ITEM_ID), "--desc", f"zh={desc_zh}", "--apply"]
        )
        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=dynamic_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            with self.assertRaisesRegex(wm.WorkshopError, "does not own"):
                wm.handle_update(ns_apply, client_factory=lambda g, t: ctx_non_owner, readback_delay=0)
        non_owner_client.submit_transaction.assert_not_called()

        # 2. Description-only update with unchanged EN + changed ZH:
        #    EN is skipped; ZH overwrites the (title, description) pair in Steamworks, so
        #    workshop_manager auto-preserves remote ZH title without touching tags/thumbnail/content.
        owner_client = Mock(account_id=42)

        def apply_tx(item_id, **kwargs):
            if kwargs["language"] == "schinese":
                # Steamworks clears omitted localized sibling fields on non-English handles.
                remote_state["6"]["ret"] = 6
                remote_state["6"]["title"] = kwargs["title"] or ""
                remote_state["6"]["desc"] = kwargs["description"] or ""
            elif kwargs["language"] == "english":
                if kwargs["title"] is not None:
                    remote_state["0"]["title"] = kwargs["title"]
                if kwargs["description"] is not None:
                    remote_state["0"]["desc"] = kwargs["description"]
            if kwargs["tags"] is not None:
                remote_state["0"]["tags"] = list(kwargs["tags"])
                remote_state["6"]["tags"] = list(kwargs["tags"])
            if kwargs["visibility_id"] is not None:
                remote_state["0"]["vis"] = int(kwargs["visibility_id"])
                remote_state["6"]["vis"] = int(kwargs["visibility_id"])
            return ["SetItemUpdateLanguage", "SetItemDescription"]

        owner_client.submit_transaction.side_effect = apply_tx
        ctx_owner = mock.MagicMock()
        ctx_owner.__enter__.return_value = owner_client
        ctx_owner.__exit__.return_value = False

        ns_dual_desc = wm.build_parser().parse_args(
            ["update", "--item-id", str(ITEM_ID), "--desc", f"en={desc_en}", "--desc", f"zh={desc_zh}", "--apply"]
        )
        out_dual = io.StringIO()
        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=dynamic_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(out_dual),
        ):
            rc = wm.handle_update(ns_dual_desc, client_factory=lambda g, t: ctx_owner, readback_delay=0)
        self.assertEqual(rc, 0)
        self.assertIn("Skipping unchanged localization(s): english", out_dual.getvalue())
        self.assertIn("(auto-preserved remote title)", out_dual.getvalue())
        self.assertIn("Verified:", out_dual.getvalue())
        owner_client.submit_transaction.assert_called_once()
        kw = owner_client.submit_transaction.call_args.kwargs
        self.assertEqual(kw["language"], "schinese")
        self.assertEqual(kw["description"], "[h1]ZH NEW[/h1]")
        self.assertEqual(kw["title"], "SOL ZH")
        self.assertEqual(remote_state["6"]["title"], "SOL ZH")
        self.assertIsNone(kw["tags"])
        self.assertIsNone(kw["thumbnail"])
        self.assertIsNone(kw["content_dir"])
        self.assertIsNone(kw["visibility_id"])

        # 3. Re-running identical content submits nothing
        owner_client.submit_transaction.reset_mock()
        out_noop = io.StringIO()
        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=dynamic_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(out_noop),
        ):
            rc_noop = wm.handle_update(ns_dual_desc, client_factory=lambda g, t: ctx_owner, readback_delay=0)
        self.assertEqual(rc_noop, 0)
        self.assertIn("Already up to date", out_noop.getvalue())
        owner_client.submit_transaction.assert_not_called()

        # 4. Combined update (EN + ZH descriptions + tags + visibility + change-note)
        desc_en.write_text("[h1]EN V2[/h1]", encoding="utf-8")
        desc_zh.write_text("[h1]ZH V2[/h1]", encoding="utf-8")
        owner_client.submit_transaction.reset_mock()
        ns_combined = wm.build_parser().parse_args(
            [
                "update",
                "--item-id",
                str(ITEM_ID),
                "--desc",
                f"en={desc_en}",
                "--desc",
                f"zh={desc_zh}",
                "--tags",
                "Balance,Trade and Economics",
                "--visibility",
                "unlisted",
                "--change-note",
                "v261119 changelog",
                "--apply",
            ]
        )
        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=dynamic_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc_comb = wm.handle_update(ns_combined, client_factory=lambda g, t: ctx_owner, readback_delay=0)
        self.assertEqual(rc_comb, 0)
        self.assertEqual(owner_client.submit_transaction.call_count, 2)
        first_kw = owner_client.submit_transaction.call_args_list[0].kwargs
        second_kw = owner_client.submit_transaction.call_args_list[1].kwargs
        self.assertEqual(first_kw["language"], "english")
        self.assertIsNone(first_kw["title"])
        self.assertEqual(first_kw["tags"], ["Balance", "Trade and Economics"])
        self.assertEqual(first_kw["visibility_id"], 3)
        self.assertEqual(first_kw["change_note"], "v261119 changelog")
        self.assertEqual(second_kw["language"], "schinese")
        self.assertEqual(second_kw["title"], "SOL ZH")
        self.assertIsNone(second_kw["tags"])
        self.assertIsNone(second_kw["visibility_id"])
        self.assertIsNone(second_kw["change_note"])
        self.assertEqual(remote_state["0"]["title"], "SOL")
        self.assertEqual(remote_state["6"]["title"], "SOL ZH")

    def test_non_english_title_only_preserves_desc_and_skip_readback_guard(self) -> None:
        desc_zh = self.root / "zh_only.txt"
        desc_zh.write_text("[h1]ZH FIRST[/h1]", encoding="utf-8")

        remote_state = {
            "0": {"title": "SOL", "desc": "[h1]EN[/h1]", "tags": ["Balance"], "vis": 0, "ret": 0, "app": wm.APP_ID, "creator": "42"},
            "6": {"title": "SOL ZH", "desc": "[h1]ZH OLD[/h1]", "tags": ["Balance"], "vis": 0, "ret": 6, "app": wm.APP_ID, "creator": "42"},
        }

        def dynamic_opener(request, timeout=30.0):
            qs = dict(k.split("=", 1) for k in request.full_url.split("?", 1)[1].split("&"))
            st = remote_state[qs["language"]]
            return _FakeResponse(
                _api_entry(
                    lang_id=int(qs["language"]),
                    returned_lang_id=st["ret"],
                    title=st["title"],
                    description=st["desc"],
                    tags=st["tags"],
                    visibility=st["vis"],
                    creator=st["creator"],
                    app_id=st["app"],
                )
            )

        owner_client = Mock(account_id=42)
        owner_client.query.return_value = {"creator": "42", "consumer_appid": wm.APP_ID}

        def apply_tx(item_id, **kwargs):
            if kwargs["language"] == "schinese":
                remote_state["6"]["ret"] = 6
                remote_state["6"]["title"] = kwargs["title"] or ""
                remote_state["6"]["desc"] = kwargs["description"] or ""
            return ["SetItemUpdateLanguage", "SetItemTitle", "SetItemDescription"]

        owner_client.submit_transaction.side_effect = apply_tx
        ctx_owner = mock.MagicMock()
        ctx_owner.__enter__.return_value = owner_client
        ctx_owner.__exit__.return_value = False

        # 1. Title-only ZH update must preserve remote ZH description
        ns_title_only = wm.build_parser().parse_args(
            ["update", "--item-id", str(ITEM_ID), "--title", "zh=SOL 新标题", "--apply"]
        )
        out_title = io.StringIO()
        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=dynamic_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(out_title),
        ):
            rc = wm.handle_update(ns_title_only, client_factory=lambda g, t: ctx_owner, readback_delay=0)
        self.assertEqual(rc, 0)
        self.assertIn("(auto-preserved remote description)", out_title.getvalue())
        kw = owner_client.submit_transaction.call_args.kwargs
        self.assertEqual(kw["language"], "schinese")
        self.assertEqual(kw["title"], "SOL 新标题")
        self.assertEqual(kw["description"], "[h1]ZH OLD[/h1]")
        self.assertEqual(remote_state["6"]["desc"], "[h1]ZH OLD[/h1]")
        self.assertEqual(remote_state["6"]["title"], "SOL 新标题")

        # 2. If schinese has no existing localization (returned_lang_id == 0 fallback to EN),
        #    do NOT copy the English title into schinese during a description-only push.
        remote_state["6"] = {
            "title": "SOL",
            "desc": "[h1]EN[/h1]",
            "tags": ["Balance"],
            "vis": 0,
            "ret": 0,
            "app": wm.APP_ID,
            "creator": "42",
        }
        owner_client.submit_transaction.reset_mock()
        ns_first_zh = wm.build_parser().parse_args(
            ["update", "--item-id", str(ITEM_ID), "--desc", f"zh={desc_zh}", "--apply"]
        )
        with (
            mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=dynamic_opener),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc_first = wm.handle_update(ns_first_zh, client_factory=lambda g, t: ctx_owner, readback_delay=0)
        self.assertEqual(rc_first, 0)
        first_kw = owner_client.submit_transaction.call_args.kwargs
        self.assertIsNone(first_kw["title"])
        self.assertEqual(first_kw["description"], "[h1]ZH FIRST[/h1]")

        # 3. Without STEAM_WEB_API_KEY, --skip-readback refuses partial non-English update,
        #    but allows an update specifying both --title LANG=... and --desc LANG=...
        owner_client.submit_transaction.reset_mock()
        ns_partial_no_key = wm.build_parser().parse_args(
            ["update", "--item-id", str(ITEM_ID), "--desc", f"zh={desc_zh}", "--skip-readback", "--apply"]
        )
        with (
            mock.patch.object(fwi, "read_api_key", return_value=None),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            self.assertRaisesRegex(wm.WorkshopError, "Refusing partial non-English update"),
        ):
            wm.handle_update(ns_partial_no_key, client_factory=lambda g, t: ctx_owner, api_key_override="", readback_delay=0)
        owner_client.submit_transaction.assert_not_called()

        ns_paired_no_key = wm.build_parser().parse_args(
            [
                "update",
                "--item-id",
                str(ITEM_ID),
                "--title",
                "zh=SOL 独立完整",
                "--desc",
                f"zh={desc_zh}",
                "--skip-readback",
                "--apply",
            ]
        )
        with (
            mock.patch.object(fwi, "read_api_key", return_value=None),
            mock.patch.object(uwt, "find_game", return_value=self.root),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc_paired = wm.handle_update(
                ns_paired_no_key,
                client_factory=lambda g, t: ctx_owner,
                api_key_override="",
                readback_delay=0,
            )
        self.assertEqual(rc_paired, 0)
        paired_kw = owner_client.submit_transaction.call_args.kwargs
        self.assertEqual(paired_kw["language"], "schinese")
        self.assertEqual(paired_kw["title"], "SOL 独立完整")
        self.assertEqual(paired_kw["description"], "[h1]ZH FIRST[/h1]")

    def _native_client(self):
        client = wm.WorkshopSteamClient(self.root, 1.0)
        client.ugc, client.utils = 1, 2
        client.api = {
            "StartItemUpdate": Mock(return_value=123),
            "SetItemUpdateLanguage": Mock(return_value=True),
            "SetItemTitle": Mock(return_value=True),
            "SetItemDescription": Mock(return_value=True),
            "SetItemVisibility": Mock(return_value=True),
            "SetItemTags": Mock(return_value=True),
            "SetItemPreview": Mock(return_value=True),
            "SetItemContent": Mock(return_value=True),
            "SubmitItemUpdate": Mock(return_value=456),
        }
        completed = uwt.UpdateCompleted()
        completed.result, completed.item_id, completed.needs_agreement = 1, ITEM_ID, False
        client.wait = Mock(return_value=completed)
        return client, completed

    def test_native_steam_client_only_calls_specified_setters(self) -> None:
        client, _ = self._native_client()
        setters = client.submit_transaction(
            ITEM_ID,
            language="zh",
            description="[h1]仅描述[/h1]",
        )
        self.assertEqual(setters, ["SetItemUpdateLanguage(schinese)", "SetItemDescription"])
        client.api["StartItemUpdate"].assert_called_once_with(1, wm.APP_ID, ITEM_ID)
        client.api["SetItemUpdateLanguage"].assert_called_once_with(1, 123, b"schinese")
        client.api["SetItemDescription"].assert_called_once_with(1, 123, "[h1]仅描述[/h1]".encode("utf-8"))
        for untouched in ("SetItemTitle", "SetItemVisibility", "SetItemTags", "SetItemPreview", "SetItemContent"):
            client.api[untouched].assert_not_called()
        client.api["SubmitItemUpdate"].assert_called_once_with(1, 123, None)
        client.wait.assert_called_once_with(456, uwt.UpdateCompleted, 3404, update_handle=123)

        # Rejected setter must abort before SubmitItemUpdate
        client2, _ = self._native_client()
        client2.api["SetItemDescription"].return_value = False
        with self.assertRaisesRegex(wm.WorkshopError, "nothing was submitted"):
            client2.submit_transaction(ITEM_ID, language="en", description="abc")
        client2.api["SubmitItemUpdate"].assert_not_called()

        # Timeout reports actionable unknown outcome
        client3, _ = self._native_client()
        client3.wait.side_effect = wm.WorkshopError("Steam request timed out")
        with self.assertRaisesRegex(wm.WorkshopError, "Submission outcome is unknown"):
            client3.submit_transaction(ITEM_ID, language="en", description="abc")

    def test_v021_tags_and_resolve_steam_dll_precedence(self) -> None:
        # 1. Verify v021 SetItemTags receives the 4th allowAdminOrCreator arg (False)
        client, _ = self._native_client()
        client.abi_version = "v021"
        setters = client.submit_transaction(
            ITEM_ID,
            language="en",
            tags=["Balance", "User Interface"],
        )
        self.assertIn("SetItemTags", setters)
        self.assertEqual(len(client.api["SetItemTags"].call_args.args), 4)
        self.assertIs(client.api["SetItemTags"].call_args.args[3], False)

        # 2. Verify v016 SetItemTags keeps 3 args
        client16, _ = self._native_client()
        client16.abi_version = "v016"
        client16.submit_transaction(
            ITEM_ID,
            language="en",
            tags=["Balance"],
        )
        self.assertEqual(len(client16.api["SetItemTags"].call_args.args), 3)

        # 3. Verify resolve_steam_dll precedence: explicit -> STEAM_API_DLL -> .workshop/bin -> find_game
        explicit_dll = self.root / "custom" / "steam_api64.dll"
        explicit_dll.parent.mkdir(parents=True)
        explicit_dll.write_bytes(b"mz")
        env_dll = self.root / "env" / "steam_api64.dll"
        env_dll.parent.mkdir(parents=True)
        env_dll.write_bytes(b"mz")
        ws_dll = self.root / ".workshop" / "bin" / "steam_api64.dll"
        ws_dll.parent.mkdir(parents=True)
        ws_dll.write_bytes(b"mz")
        game_root = self.root / "game_root"
        (game_root / "binaries").mkdir(parents=True)
        game_dll = game_root / "binaries" / "steam_api64.dll"
        game_dll.write_bytes(b"mz")

        with mock.patch.dict(wm.os.environ, {"STEAM_API_DLL": str(env_dll)}):
            self.assertEqual(
                wm.resolve_steam_dll(explicit_dll, game_root, self.root),
                explicit_dll.resolve(),
            )
            self.assertEqual(
                wm.resolve_steam_dll(None, game_root, self.root),
                env_dll.resolve(),
            )
        with mock.patch.dict(wm.os.environ, {}, clear=False):
            wm.os.environ.pop("STEAM_API_DLL", None)
            self.assertEqual(
                wm.resolve_steam_dll(None, None, self.root),
                ws_dll.resolve(),
            )
            self.assertEqual(
                wm.resolve_steam_dll(None, game_root, self.root),
                game_dll.resolve(),
            )


if __name__ == "__main__":
    unittest.main()
