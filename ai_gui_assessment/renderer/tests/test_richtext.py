import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eu5_gui_renderer import text
from eu5_gui_renderer.data import TextIcons
from eu5_gui_renderer.pdx import parse


class RichTextTests(unittest.TestCase):
    def test_registered_and_generated_icons_use_their_own_reference_size(self):
        icons = TextIcons([parse('texticon={ icon=badge iconsize={ size={24 12} fontsize=12 } }')])
        rt = text.RichText("@badge!@wheat!", text.TextStyle(None, size=15), icons)
        badge, goods = rt.items
        self.assertEqual(badge[3]["size"], [30, 15])
        self.assertEqual(goods[0], 30)
        self.assertAlmostEqual(goods[5], 32 * 15 / 18)

    def test_icon_measurement_and_bitmap_follow_active_fontsize(self):
        icons = {"small": {"texture": "a", "size": [32, 16], "fontsize": "16"},
                 "default": {"texture": "a", "size": [32, 16]}}
        formats = type("Formats", (), {"resolve": lambda _, name: {"size": 8}})()
        rt = text.RichText("@small!@default!#smaller @default!#!", text.TextStyle(formats, size=15), icons)
        self.assertEqual([(i[0], i[5]) for i in rt.items], [(0, 30), (30, 30), (60, 16)])
        self.assertEqual(icons["small"]["size"], [32, 16])
        image = Image.new("RGBA", (90, 30))
        with patch("eu5_gui_renderer.textures.TEXTURES.load", return_value=Image.new("RGBA", (1, 1), "red")):
            rt.draw(image, 0, 0, 1)
        self.assertEqual(image.getbbox(), (0, 3, 76, 18))
        self.assertEqual(image.crop((60, 0, 90, 30)).getbbox(), (0, 6, 16, 14))

    def test_shared_texture_keeps_first_size_across_files_and_reports_both_names(self):
        def declaration(name, texture, width):
            return f'texticon = {{ icon={name} iconsize={{ texture="{texture}" size={{ {width} 16 }} }} }}'
        first = parse(declaration("first", "a.dds", 24), "first.gui")
        others = parse("\n".join([declaration("same", "a.dds", 24), declaration("smaller", "a.dds", 12),
                                  declaration("separate", "b.dds", 12)]), "hud.gui")
        icons = TextIcons([first, others])
        self.assertEqual(icons.get("smaller")["size"], [24, 16])
        self.assertEqual(icons.get("separate")["size"], [12, 16])
        self.assertEqual(icons.shared_texticon_texture_sizes, [{
            "texture": "a.dds", "first_icon": "first", "first_size": [24, 16],
            "icon": "smaller", "declared_size": [12, 16], "source": "hud.gui", "line": 2,
        }])

    @unittest.skipUnless(text.TTFont and text.FONT_DIR.is_dir(), "requires fontTools and installed game fonts")
    def test_atlas_pitch_in_layout_wrapping_and_draw(self):
        label = "Civilian"
        for scale in (1, 2):
            px = 15 * scale
            latin, _ = text.font_pair("StandardGameFont", "regular", px)
            with text.TTFont(latin.path) as font:
                cmap, hmtx = font.getBestCmap(), font["hmtx"]
                advances = [round(hmtx[cmap[ord(ch)]][0] * px / font["head"].unitsPerEm) for ch in label]
            rt = text.RichText(label + "@end!", text.TextStyle(None), {"end": {"size": [16, 16]}}, scale)
            self.assertEqual(rt.items[-1][0], sum(advances) / scale)
            target = Image.new("RGBA", (200, 80))
            with patch.object(ImageDraw.ImageDraw, "text", autospec=True) as draw:
                rt.draw(target, 0, 0, scale)
            self.assertEqual([(c.args[2], c.args[1][0]) for c in draw.call_args_list],
                             [(ch, sum(advances[:i])) for i, ch in enumerate(label)])
            wrapped = text.RichText(label + "@end!", text.TextStyle(None), {"end": {"size": [16, 16]}},
                                    scale, max_width=sum(advances) / scale + 14, multiline=True)
            self.assertEqual(wrapped.items[-1][1], 1)

    def test_pillow_fallback_preserves_chunk_pitch(self):
        class Font:
            path = "unavailable.ttf"
            size = 15
            def getlength(self, chunk):
                return 12.5

        with patch.object(text, "TTFont", None):
            self.assertIsNone(text._font_metrics(Font.path))
            self.assertEqual(text._glyph_run(Font(), "xy"), ([("xy", 0)], 12.5))
        with patch.object(text, "_font_metrics", return_value=(1000, {ord("x"): 500})):
            self.assertEqual(text._glyph_run(Font(), "xy"), ([("xy", 0)], 12.5))

    @unittest.skipUnless(text.TTFont and text.FONT_DIR.is_dir(), "requires fontTools and installed game fonts")
    def test_localized_cjk_fallback_face_and_advance(self):
        for language, region, sample in [("japanese", "JP", "海岸"), ("korean", "KR", "해안")]:
            with self.subTest(language=language), patch.object(text, "LANGUAGE", language):
                text.font_pair.cache_clear()
                self.addCleanup(text.font_pair.cache_clear)
                _, cjk = text.font_pair("StandardGameFont", "regular", 15)
                self.assertEqual(Path(cjk.path).name, f"NotoSans{region}-Regular.ttf")
                with text.TTFont(cjk.path) as font:
                    width = sum(round(font["hmtx"][font.getBestCmap()[ord(ch)]][0] * 15 /
                                      font["head"].unitsPerEm) for ch in sample)
                self.assertEqual(text.RichText(sample, text.TextStyle(None), {}, scale=1).width, width)
