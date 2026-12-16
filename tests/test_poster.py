import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "metakroma-poster/scripts"))
import poster as p


class TestPoster(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "brief.json"
        p.init(self.path, "emotion", True)
        self.d = json.loads(self.path.read_text(encoding="utf-8"))

    def run_cli(self, *args):
        self.path.write_text(json.dumps(self.d), encoding="utf-8")
        with patch.object(sys, "argv", ["poster.py", args[0], str(self.path), *args[1:]]):
            with redirect_stdout(StringIO()) as buf:
                p.main()
        return Path(buf.getvalue().strip())

    def test_categories(self):
        for cat in p.LIB["profiles"]:
            self.d["category"] = cat
            self.d["capabilities"] = []
            self.d["selected"] = p.recommend(self.d)
            p.validate(self.d)
            self.assertEqual(len(self.d["selected"]), 4)
            self.assertNotIn("sources", self.d["selected"])

    def test_bounds_and_evidence(self):
        for choices in ["feel ask action", "feel ask action action", "feel specific ask sources",
                        "feel ask action specific compare low context"]:
            self.d["selected"] = choices.split()
            with self.assertRaises(ValueError):
                p.validate(self.d)
        self.d["capabilities"].append("citations")
        self.d["selected"] = "feel specific ask sources".split()
        p.validate(self.d)
        self.d["url"] = "javascript:alert(1)"
        with self.assertRaises(ValueError):
            p.validate(self.d)

    def test_inputs(self):
        self.d["custom"] = {"mine": ["<b>细节</b>", "自己的话"]}
        self.d["selected"] = "mine feel specific ask".split()
        p.validate(self.d)
        card = p.build(self.d, {"qa_image": "same_image"})
        self.assertLess(card.index("&lt;b&gt;细节"), card.index("情绪有回应"))
        self.assertNotIn("自己的话", card)
        self.assertIn("same_image", card)
        self.assertIn('class="sun"', card)
        self.d["bio"] = ["个人简介"]
        self.assertIn('class="brief"', p.build(self.d, {}))
        self.assertIn('class="portrait"', p.build(self.d, {"portrait": "pic"}))
        with self.assertRaises(ValueError):
            p.read_image(self.root, "../external.png")

    def test_short_copy_wraps_between_phrases(self):
        self.assertEqual(p.line_breaks("在家人面前没说完的委屈，可以在这里慢慢说。"),
                         "在家人面前没说完的委屈，\n可以在这里慢慢说。")
        self.assertEqual(p.line_breaks("先体验，\n再决定"), "先体验，\n再决定")

    def test_specialties(self):
        self.assertNotIn("channels", self.d)
        self.assertNotIn("side", self.d["media"])
        self.d.update(agent_tags=[" 复习规划", "错题分析", "复习规划", "择校", "真题", "面试"],
                      intro="擅长方向：写作、阅读。")
        card = p.build(self.d, {})
        self.assertIn("擅长方向", card)
        self.assertIn("复习规划 · 错题分析 · 择校 · 真题", card)
        self.assertNotIn("人际关系", card)
        self.d["topics"] = ["错题分析", "面试"]
        self.assertEqual(p.specialties(self.d), ["错题分析", "面试"])
        self.d.update(topics=[], agent_tags=[])
        self.assertEqual(p.specialties(self.d), ["写作", "阅读"])
        self.d["intro"] = "擅长解答NPD、有毒关系、创伤疗愈等问题"
        self.assertEqual(p.specialties(self.d), ["NPD", "有毒关系", "创伤疗愈"])
        self.d["intro"] = "我不擅长理财、投资。"
        self.assertEqual(p.specialties(self.d), [])
        self.d["intro"] = "你好，有什么想聊的？"
        self.assertNotIn("擅长方向", p.build(self.d, {}))
        self.d["agent_tags"] = "错误字段"
        with self.assertRaises(ValueError):
            p.validate(self.d)

    def test_choices_show_topics_and_eligible_copy(self):
        self.d["capabilities"].append("citations")
        self.d["topics"] = ["沟通", "情绪困扰"]
        self.path.write_text(json.dumps(self.d), encoding="utf-8")
        with patch.object(sys, "argv", ["poster.py", "choices", str(self.path)]):
            with redirect_stdout(StringIO()) as buf:
                p.main()
        lines = buf.getvalue().splitlines()
        self.assertIn("沟通 · 情绪困扰", lines[0])
        self.assertIn("情绪有回应 → 按你的情况分析 → 尽情追问没负担 → 答案可查证", lines[1])
        self.assertTrue(lines[2].startswith("01. 情绪有回应"))

    def test_profiles_do_not_share_tags(self):
        for category in p.LIB["profiles"]:
            path = self.root / f"{category}.json"
            p.init(path, category, True)
            d = json.loads(path.read_text(encoding="utf-8"))
            p.validate(d)
            self.assertEqual("情绪困扰" in p.specialties(d), category == "emotion")
            self.assertEqual("复习规划" in p.specialties(d), category == "exam")
            empty = self.root / f"empty-{category}.json"
            p.init(empty, category, False)
            self.assertFalse(p.specialties(json.loads(empty.read_text(encoding="utf-8"))))

    def test_real_render(self):
        with self.assertRaises(ValueError):
            self.run_cli("export", "--confirm", "no-preview")
        preview = self.run_cli("preview")
        ident = preview.name.split("-")[-1]
        original = self.d["question"]
        self.d["question"] += "改"
        with self.assertRaises(ValueError):
            self.run_cli("export", "--confirm", ident)
        self.d["question"] = original
        release = self.run_cli("export", "--confirm", ident)
        for folder, size in [(preview, (1080, 1920)), (release, (2160, 3840))]:
            self.assertEqual([f.name for f in folder.iterdir()], ["poster.png"])
            with Image.open(folder / "poster.png") as im:
                self.assertEqual(im.size, size)
        # A generic swatch exercises the optional portrait branch without a real person's photo.
        Image.new("RGB", (460, 600), "#77553a").save(self.root / "sample.png")
        self.d.update(channels=["wechat", "xhs"], selected="specific ask context feel action low".split(),
                      details=True, media={"portrait": "sample.png", "side": "not-needed.png"}, bio=["练习沟通"])
        self.assertEqual([f.name for f in self.run_cli("preview").iterdir()], ["poster.png"])
        self.d["custom"] = {"feel": ["过长" * 80, ""]}
        with self.assertRaisesRegex(ValueError, "排版超出"):
            self.run_cli("preview")


if __name__ == "__main__":
    unittest.main()
