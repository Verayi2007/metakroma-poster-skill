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
import capture
from playwright.sync_api import sync_playwright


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
            self.assertTrue(4 <= len(self.d["selected"]) <= 6)
            self.assertNotIn("sources", self.d["selected"])

    def test_bounds_and_evidence(self):
        for choices in ["feel ask now", "feel ask now now", "feel specific ask sources",
                        "feel ask now specific now_when low context"]:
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

    def test_screenshot_and_excerpt(self):
        d = self.d
        d.update(demo=False, url="https://test.invalid/agent", details=True,
                 qa_topic="人际关系", qa_edited=True, answer_focus="晚点答复你")
        with self.assertRaisesRegex(ValueError, "真实界面截图"):
            p.validate(d)
        d["media"]["intro_image"] = "real.png"
        with self.assertRaisesRegex(ValueError, "真实头像"):
            p.validate(d, final=True)
        d["media"]["avatar"] = "real-avatar.png"
        p.validate(d, final=True)
        card = p.build(d, {"intro_image": "real.png", "avatar":"real-avatar.png"})
        self.assertIn("real-avatar.png", card)
        self.assertIn("点击查看小禾原话", card)
        self.assertIn("引用图标示意", card)
        self.assertIn('class="source-guide"', card)
        self.assertLess(card.index("real.png"), card.index("人际关系 · 问答节选 · AI 整理"))
        self.assertNotIn('class="bar"', card)
        self.assertNotIn('<small>', card)
        self.assertNotIn("说不清哪里难受", card)
        self.assertIn("<mark>晚点答复你</mark>", card)
        d["answer_focus"] = "杜撰的内容"
        with self.assertRaisesRegex(ValueError, "answer_focus"):
            p.validate(d)
        d.update(answer_focus="", source_example=True)
        d["media"]["qa_image"] = "example.png"
        with self.assertRaisesRegex(ValueError, "qa_image"):
            p.validate(d)
        d["qa_edited"] = False
        p.validate(d)
        with self.assertRaisesRegex(ValueError, "示意"):
            p.validate(d, final=True)

    def test_capture_is_bound_to_agent(self):
        file = self.root / "ui.png"
        Image.new("RGB", (700, 660), "#ededff").save(file)
        data = file.read_bytes()
        name = "intro-" + p.shot_digest(self.d, data) + ".png"
        file.rename(self.root / name)
        p.read_image(self.root, name, self.d)
        for key in ("agent", "url"):
            wrong = {**self.d, key:self.d[key]+"2"}
            with self.assertRaisesRegex(ValueError, "不匹配"):
                p.read_image(self.root, name, wrong)
        with self.assertRaisesRegex(ValueError, "编号不符"):
            capture.check_destination("https://test.invalid/?agentId=1", "https://test.invalid/?agentId=2")

    def test_adaptive_capture(self):
        from io import BytesIO
        with sync_playwright() as pw:
            browser = p.launch_browser(pw)
            try:
                context = browser.new_context(viewport={"width": 400, "height": 900}, device_scale_factor=3)
                page = context.new_page()
                heights = []
                for i, name in enumerate(("练习室", "学习室")):
                    page.set_content("<style>div{padding:8px;font-size:16px}</style>"
                                     + f"<h2>{name}</h2>" + "<div>这里是简介。</div>" * (1+i)
                                     + "<div>怎么开口提问？</div><div>未订阅</div><div>发送</div>")
                    data, _ = capture.capture(page, {"agent":name})
                    with Image.open(BytesIO(data)) as im:
                        self.assertEqual(im.width, 1200)
                        heights.append(im.height)
                        self.assertLess(im.height, page.get_by_text("未订阅").bounding_box()["y"]*3+24)
                self.assertGreater(heights[1], heights[0])
                page.set_content("<h2>学习室</h2><div>保研相关的问题</div>"
                                 "<div class='quick-grid-scroll' style='margin:12px 0'>"
                                 "<button class='quick'>第一道题</button><button class='quick'>第二道题</button></div>"
                                 "<p style='height:110px;background:#ff3300'>风险提示</p>"
                                 "<div class='agent-message' style='background:#16994f'><p class='bubble'>你好，欢迎来提问。</p></div>"
                                 "<footer style='margin-top:80px'>未订阅</footer>")
                draft = {"agent":"学习室", "question":"第二道题"}
                data, mark = capture.capture(page, draft)
                self.assertEqual(mark["text"], "点此提问")
                pill = page.locator(".quick").last.bounding_box()
                self.assertEqual(draft["greeting"],"你好，欢迎来提问。")
                box = page.locator(".bubble").bounding_box()
                with Image.open(BytesIO(data)) as im:
                    self.assertLess(im.height, int(3*(box["y"]+box["height"]-100)))
                    self.assertAlmostEqual(mark["y"]*im.height, 3*(pill["y"]+pill["height"]/2), delta=2)
                    colors = {rgb for _,rgb in im.convert("RGB").getcolors(100000)}
                    self.assertNotIn((255,51,0), colors)
                    self.assertIn((22,153,79), colors)
                with self.assertRaisesRegex(ValueError, "全名"):
                    capture.capture(page, {"agent":"不匹配"})
            finally:
                browser.close()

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
        self.assertIn("情绪有回应 → 按你的处境想想怎么说", lines[1])
        self.assertIn("尽情追问没负担", lines[1])
        self.assertIn("答案可查证", lines[1])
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
        self.d.update(demo=False, url="https://test.invalid/agent", channels=["wechat", "xhs"], selected="specific ask context feel now low".split(),
                      details=True, media={"portrait": "sample.png", "avatar":"sample.png", "intro_image":"sample.png", "side": "not-needed.png"}, bio=["练习沟通"])
        self.d.update(qa_edited=True, qa_topic="人际关系", answer_focus="晚点答复你")
        folder = self.run_cli("preview")
        self.assertEqual([f.name for f in folder.iterdir()], ["poster.png"])
        exported = self.run_cli("export", "--confirm", folder.name.split("-")[-1])
        self.assertEqual([f.name for f in exported.iterdir()], ["poster.png"])
        self.d["custom"] = {"feel": ["过长" * 80, ""]}
        with self.assertRaisesRegex(ValueError, "排版超出"):
            self.run_cli("preview")


if __name__ == "__main__":
    unittest.main()
