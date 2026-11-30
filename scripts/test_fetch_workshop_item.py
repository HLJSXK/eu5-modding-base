#!/usr/bin/env python3
"""Offline regression suite for fetch_workshop_item.py."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import fetch_workshop_item as fwi  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class FetchWorkshopItemTests(unittest.TestCase):
    def test_language_aliases_and_invalid_values(self) -> None:
        cases = [
            ("english", ("english", 0)),
            ("en", ("english", 0)),
            (" EN ", ("english", 0)),
            ("schinese", ("schinese", 6)),
            ("zh", ("schinese", 6)),
            ("zh-cn", ("schinese", 6)),
            ("ZH_CN", ("schinese", 6)),
            ("simp_chinese", ("schinese", 6)),
            ("tchinese", ("tchinese", 7)),
            ("zh-tw", ("tchinese", 7)),
            ("zh_tw", ("tchinese", 7)),
            ("koreana", ("koreana", 4)),
            ("korean", ("koreana", 4)),
            ("indonesian", ("indonesian", 29)),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(fwi.resolve_language(raw), expected)

        for bad in ["", "   ", "klingon", "30", "-1", "6"]:
            with self.subTest(bad=bad):
                with self.assertRaises(fwi.ToolError):
                    fwi.resolve_language(bad)

    def test_read_api_key_prefers_env_then_registry(self) -> None:
        self.assertEqual(
            fwi.read_api_key(
                env={"STEAM_WEB_API_KEY": " env-secret "},
                registry_reader=lambda: "reg-secret",
            ),
            "env-secret",
        )
        self.assertEqual(
            fwi.read_api_key(
                env={"STEAM_WEB_API_KEY": "   "},
                registry_reader=lambda: " reg-secret ",
            ),
            "reg-secret",
        )
        self.assertIsNone(
            fwi.read_api_key(env={}, registry_reader=lambda: None)
        )

    def test_secret_never_leaks_in_http_or_url_errors(self) -> None:
        secret = "SECRET_KEY_ABC+123"
        encoded = urllib.parse.quote(secret, safe="")

        def http_err_opener(request, timeout=30.0):
            raise urllib.error.HTTPError(
                url=request.full_url,
                code=403,
                msg=f"Forbidden for key={secret}&raw={encoded}",
                hdrs=None,  # type: ignore[arg-type]
                fp=None,
            )

        with self.assertRaises(fwi.ToolError) as ctx:
            fwi.fetch_item_details(
                3698931463,
                language="zh",
                api_key=secret,
                opener=http_err_opener,
            )
        msg = str(ctx.exception)
        self.assertNotIn(secret, msg)
        self.assertNotIn(encoded, msg)
        self.assertIn("<REDACTED>", msg)

        def url_err_opener(request, timeout=30.0):
            raise urllib.error.URLError(
                f"GET https://api.steampowered.com/?key={secret}&id=1 failed"
            )

        with self.assertRaises(fwi.ToolError) as ctx2:
            fwi.fetch_item_details(
                3698931463,
                language="zh",
                api_key=secret,
                opener=url_err_opener,
            )
        msg2 = str(ctx2.exception)
        self.assertNotIn(secret, msg2)
        self.assertIn("key=<REDACTED>", msg2)

        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(fwi, "read_api_key", return_value=secret),
            mock.patch.object(fwi.urllib.request, "urlopen", side_effect=url_err_opener),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            rc = fwi.main(["--item-id", "3698931463", "--lang", "zh"])
        self.assertEqual(rc, 2)
        self.assertNotIn(secret, stdout.getvalue() + stderr.getvalue())

    def test_authenticated_schinese_response_and_out_file(self) -> None:
        captured: list[tuple[str, str]] = []
        bbcode = "[h1]生活水平[/h1]\n动态[b]经济[/b]模型"

        def ok_opener(request, timeout=30.0):
            captured.append((request.get_method(), request.full_url))
            return _FakeResponse(
                {
                    "response": {
                        "publishedfiledetails": [
                            {
                                "publishedfileid": "3698931463",
                                "result": 1,
                                "language": 6,
                                "consumer_appid": 3450310,
                                "creator": "76561198000000001",
                                "visibility": 0,
                                "hcontent_file": "111222333",
                                "hcontent_preview": "444555666",
                                "file_size": "123456",
                                "preview_file_size": "65432",
                                "revision": 5,
                                "revision_change_number": "7",
                                "title": "[v1.4] Standard of Living - 生活水平需求",
                                "file_description": bbcode,
                                "time_updated": 1763510400,
                                "tags": [{"tag": "Economy"}, {"tag": "Balance"}],
                            }
                        ]
                    }
                }
            )

        record = fwi.fetch_item_details(
            3698931463,
            language="zh",
            api_key="dummy-key",
            opener=ok_opener,
        )
        self.assertEqual(len(captured), 1)
        method, url = captured[0]
        self.assertEqual(method, "GET")
        self.assertIn("IPublishedFileService/GetDetails/v1/", url)
        self.assertIn("language=6", url)
        self.assertEqual(record["source"], "IPublishedFileService/GetDetails/v1")
        self.assertEqual(record["language"], "schinese")
        self.assertEqual(record["language_id"], 6)
        self.assertEqual(record["returned_language_id"], 6)
        self.assertEqual(record["description"], bbcode)
        self.assertEqual(record["utf8_bytes"], len(bbcode.encode("utf-8")))
        self.assertFalse(record["exceeds_ugc_8000_byte_limit"])
        self.assertEqual(record["tags"], ["Economy", "Balance"])
        self.assertEqual(record["creator"], "76561198000000001")
        self.assertEqual(record["visibility"], 0)
        self.assertEqual(record["hcontent_file"], "111222333")
        self.assertEqual(record["hcontent_preview"], "444555666")
        self.assertEqual(record["file_size"], "123456")
        self.assertEqual(record["preview_file_size"], "65432")
        self.assertEqual(record["revision"], 5)
        self.assertEqual(record["revision_change_number"], "7")

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "nested" / "sol_zh.bbcode"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with (
                mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
                mock.patch.object(fwi.urllib.request, "urlopen", side_effect=ok_opener),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                rc = fwi.main(
                    ["--item-id", "3698931463", "--lang", "zh", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            raw_bytes = out_file.read_bytes()
            self.assertFalse(raw_bytes.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(raw_bytes.decode("utf-8"), bbcode)
            self.assertIn("Source: IPublishedFileService/GetDetails/v1", stdout.getvalue())
            self.assertIn(
                "Title: [v1.4] Standard of Living - 生活水平需求", stdout.getvalue()
            )

            # --json and >8000-byte warning check
            long_bbcode = "字" * 2700  # 8100 UTF-8 bytes
            def long_opener(request, timeout=30.0):
                return _FakeResponse(
                    {
                        "response": {
                            "publishedfiledetails": [
                                {
                                    "publishedfileid": "3698931463",
                                    "result": 1,
                                    "language": 6,
                                    "title": "Long Desc",
                                    "file_description": long_bbcode,
                                }
                            ]
                        }
                    }
                )

            json_out = io.StringIO()
            json_err = io.StringIO()
            with (
                mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
                mock.patch.object(fwi.urllib.request, "urlopen", side_effect=long_opener),
                contextlib.redirect_stdout(json_out),
                contextlib.redirect_stderr(json_err),
            ):
                rc_json = fwi.main(
                    ["--item-id", "3698931463", "--lang", "zh", "--json"]
                )
            self.assertEqual(rc_json, 0)
            parsed = json.loads(json_out.getvalue())
            self.assertTrue(parsed["exceeds_ugc_8000_byte_limit"])
            self.assertEqual(parsed["utf8_bytes"], 8100)
            self.assertIn("WARNING:", json_err.getvalue())

            desc_out = io.StringIO()
            desc_err = io.StringIO()
            with (
                mock.patch.object(fwi, "read_api_key", return_value="dummy-key"),
                mock.patch.object(fwi.urllib.request, "urlopen", side_effect=ok_opener),
                contextlib.redirect_stdout(desc_out),
                contextlib.redirect_stderr(desc_err),
            ):
                rc_desc = fwi.main(
                    ["--item-id", "3698931463", "--lang", "zh", "--description-only"]
                )
            self.assertEqual(rc_desc, 0)
            self.assertEqual(desc_out.getvalue().rstrip("\r\n"), bbcode)

    def test_missing_key_falls_back_for_english_and_rejects_schinese(self) -> None:
        with self.assertRaises(fwi.ToolError):
            fwi.fetch_item_details(
                3698931463,
                language="zh",
                api_key="",
                key_reader=lambda: None,
            )

        captured: list[tuple[str, str, bytes | None]] = []

        def fallback_opener(request, timeout=30.0):
            captured.append((request.get_method(), request.full_url, request.data))
            return _FakeResponse(
                {
                    "response": {
                        "publishedfiledetails": [
                            {
                                "publishedfileid": "3698931463",
                                "result": 1,
                                "consumer_app_id": 3450310,
                                "title": "[v1.4] Standard of Living",
                                "description": "[h1]English BBCode[/h1]",
                                "time_updated": 1763510400,
                                "tags": [{"tag": "Economy"}],
                            }
                        ]
                    }
                }
            )

        record = fwi.fetch_item_details(
            3698931463,
            language="en",
            api_key="",
            opener=fallback_opener,
        )
        self.assertEqual(len(captured), 1)
        method, url, body = captured[0]
        self.assertEqual(method, "POST")
        self.assertIn("ISteamRemoteStorage/GetPublishedFileDetails/v1/", url)
        self.assertIsNotNone(body)
        self.assertIn(b"publishedfileids%5B0%5D=3698931463", body)
        self.assertEqual(record["source"], "ISteamRemoteStorage/GetPublishedFileDetails/v1")
        self.assertEqual(record["language"], "english")
        self.assertEqual(record["description"], "[h1]English BBCode[/h1]")


if __name__ == "__main__":
    unittest.main()
