import json
import sys
import tempfile
import unittest
import zipfile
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
        pages = p.build(self.d, {"qa_image": "same_image"})
        self.assertLess(pages["wechat"].index("&lt;b&gt;细节"), pages["wechat"].index("情绪有回应"))
        self.assertNotIn("自己的话", pages["wechat"])
        self.assertIn("same_image", pages["wechat"])
        self.assertIn("same_image", pages["xhs-2"])
        self.assertIn('class="sun"', pages["wechat"])
        self.d["bio"] = ["个人简介"]
        self.assertIn('class="brief"', p.build(self.d, {})["wechat"])
        self.assertIn('class="portrait"', p.build(self.d, {"portrait": "pic"})["wechat"])
        with self.assertRaises(ValueError):
            p.read_image(self.root, "../external.png")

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
        with zipfile.ZipFile(release / "posters.zip") as z:
            self.assertEqual(set(z.namelist()), {"wechat-hd.png", "wechat.png", "xhs-1.png", "xhs-2.png",
                                                 "xhs-3.png", "source.html"})
            self.assertIn("不可发布", z.read("source.html").decode())
        for k, size in [("wechat-hd", (2160, 3840)), ("wechat", (1080, 1920)), ("xhs-3", (1080, 1440))]:
            with Image.open(release / (k + ".png")) as im:
                self.assertEqual(im.size, size)
        # A generic swatch exercises the optional portrait branch without a real person's photo.
        Image.new("RGB", (460, 600), "#77553a").save(self.root / "sample.png")
        self.d.update(channels=["wechat"], selected="specific ask context feel action low".split(),
                      details=True, media={"portrait": "sample.png"}, bio=["练习沟通"])
        self.assertTrue((self.run_cli("preview") / "wechat.png").exists())
        self.d["custom"] = {"feel": ["过长" * 80, ""]}
        with self.assertRaisesRegex(ValueError, "排版超出"):
            self.run_cli("preview")


if __name__ == "__main__":
    unittest.main()
