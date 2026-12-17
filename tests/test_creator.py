import base64
import io
import json
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "metakroma-poster/scripts"))
import creator
import form
import poster as p


def image_file(path, color="#77553a"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(path)
    return path


def photo_data(color="#77553a"):
    buf = io.BytesIO()
    Image.new("RGB", (60, 80), color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def real_brief(folder, portrait=True):
    d = p.new_brief("emotion")
    d.update(name="小禾", agent="小禾的练习室",
             url="https://h5.metakroma.com/pages/dialog/detail?agentId=1",
             intro="陪你练习表达。", prompts=["怎么开口？"], question="怎么开口？",
             answer="先说事实，再说感受。", agent_tags=["情绪困扰"],
             qa_edited=True, capabilities=["knowledge", "followup", "context"],
             bio=["练习者小禾", "沟通练习 3 年"],
             selected=["feel", "specific", "pattern", "say"],
             custom={}, ai_recommended=["feel", "specific", "pattern", "say"])
    folder.mkdir(parents=True, exist_ok=True)
    for key, name in (("intro_image", "intro-field.png"), ("avatar", "avatar-field.png")):
        image_file(folder / name)
        d["media"][key] = name
    if portrait:
        image_file(folder / "portrait-field.png")
        d["media"]["portrait"] = "portrait-field.png"
    return d


@contextmanager
def local_form(session, token="test-token"):
    server = ThreadingHTTPServer(("127.0.0.1", 0), form.handler(session, token))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}/{token}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@contextmanager
def browser_page(url):
    with sync_playwright() as pw:
        browser = p.launch_browser(pw)
        try:
            page = browser.new_page(viewport={"width": 1180, "height": 880}, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            yield page, errors
        finally:
            browser.close()


class TestCreator(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_pick_result(self):
        rows = [{"name": "同名", "key": "a"}, {"name": "同名", "key": "b"},
                {"name": "其他", "key": "c"}]
        self.assertIsNone(creator.pick_result(rows, "同名"))
        self.assertIsNone(creator.pick_result(rows, " 同名 "))
        self.assertEqual(creator.pick_result(rows, "同名", "b")["key"], "b")
        self.assertEqual(creator.pick_result(rows, "其他")["key"], "c")
        with self.assertRaisesRegex(ValueError, "无法区分|候选"):
            creator.pick_result(rows, "同名", "missing")

    def test_approved_values_and_offer(self):
        self.assertEqual(len(p.LIB["groups"]), 11)
        for category in p.LIB["profiles"]:
            d = p.new_brief(category)
            self.assertTrue(all(p.LIB["map"][k] in p.LIB["groups"] for k in p.menu(d)))
        row = {"name":"保研冬令营", "intro":"保研问题", "tags":["保研规划"]}
        d = creator.build_profile(row,"https://h5.metakroma.com/pages/dialog/detail?agentId=7",[])
        creator.apply_public_terms(d,"可先免费提问一次")
        self.assertGreaterEqual(len(p.available(d))-len(d["selected"]),30)
        self.assertTrue({"plan","mistake","school","free_five","voice","sources"}.isdisjoint(p.available(d)))
        self.assertEqual(len(set(p.LIB["map"][k] for k in d["selected"])),len(d["selected"]))
        creator.apply_public_terms(d,"免费体验 5 次")
        self.assertIn("free_five", p.available(d))
        self.assertIn("free_five", d["selected"])

    def test_category(self):
        self.assertEqual(creator.category_for("原生家庭 情绪困扰"), "emotion")
        self.assertEqual(creator.category_for("考研 复习规划"), "exam")
        self.assertEqual(creator.category_for("合同 风险"), "consult")
        self.assertEqual(creator.category_for("随便聊聊"), "general")

    def test_build_profile(self):
        row = {"name": "小禾的练习室", "intro": "陪你练习表达。", "tags": ["情绪困扰"]}
        prompts = ["怎么开口？", "怎么拒绝？", "第三个问题", "第四个问题", "第五个问题"]
        d = creator.build_profile(
            row, "https://h5.metakroma.com/pages/dialog/detail?agentId=7&from=share", prompts)
        self.assertEqual(d["agent"], "小禾的练习室")
        self.assertEqual(d["name"], "小禾的练习室")
        self.assertEqual(d["url"], "https://h5.metakroma.com/pages/dialog/detail?agentId=7")
        self.assertEqual(d["prompts"], prompts[:4])
        self.assertEqual(d["question"], prompts[0])
        self.assertEqual(d["category"], "emotion")
        self.assertEqual(d["selected"], p.recommend(d))

    def test_build_profile_rejects_bad_url(self):
        row = {"name": "小禾的练习室", "intro": "", "tags": []}
        bad = [
            "http://h5.metakroma.com/pages/dialog/detail?agentId=1",
            "https://evil.example/pages/dialog/detail?agentId=1",
            "https://h5.metakroma.com/pages/dialog/detail",
            "https://h5.metakroma.com/pages/dialog/detail?agentId=abc",
            "https://h5.metakroma.com/pages/dialog/detail?agentId=1&agentId=2",
            "https://h5.metakroma.com/other?agentId=1",
        ]
        for url in bad:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "入口"):
                creator.build_profile(row, url, [])

    def test_apply_recommendations(self):
        d = real_brief(self.root / "media")
        d.pop("ai_recommended")
        d["capabilities"] = ["followup"]
        ranked = ["specific", "feel", "ask", "pattern"]
        creator.apply_recommendations(d, ranked)
        self.assertEqual(d["ai_recommended"], ranked)
        self.assertEqual(d["selected"], ranked)
        d["manual_order"] = True
        manual = ["feel", "specific", "pattern", "ask"]
        d["selected"] = manual
        creator.apply_recommendations(d, ["ask", "pattern", "feel", "specific"])
        self.assertEqual(d["selected"], manual)
        self.assertEqual(d["ai_recommended"], ["ask", "pattern", "feel", "specific"])
        with self.assertRaisesRegex(ValueError, "4～6"):
            creator.apply_recommendations(d, ["feel", "feel", "specific", "pattern"])
        with self.assertRaisesRegex(ValueError, "能力"):
            creator.apply_recommendations(d, ["feel", "specific", "pattern", "sources"])

    def test_form_data_and_personalize(self):
        folder = self.root / "media"
        d = real_brief(folder)
        model = creator.form_data(d, folder)
        self.assertEqual(model["agent"], d["agent"])
        self.assertEqual(model["bio"], "练习者小禾\n沟通练习 3 年")
        self.assertEqual(model["source"], "ai")
        self.assertEqual(model["selected"], d["selected"])
        self.assertEqual(model["recommended"], d["ai_recommended"])
        self.assertEqual(set(model["media"]), {"intro_image", "avatar", "portrait"})
        self.assertTrue(all(value.startswith("data:image/png;base64,") for value in model["media"].values()))
        feel = next(option for option in model["options"] if option["id"] == "feel")
        self.assertEqual(feel["title"], "情绪有回应")
        self.assertTrue(feel["reason"])
        d.pop("ai_recommended")
        self.assertEqual(creator.form_data(d, folder)["source"], "rules")

        order = ["say", "feel", "specific", "pattern"]
        chosen = creator.personalize(d, order, " 第一行 \n\n第二行\n第三行\n", "pic.png")
        self.assertEqual(chosen["selected"], order)
        self.assertEqual(chosen["bio"], ["第一行", "第二行", "第三行"])
        self.assertTrue(chosen["manual_order"])
        self.assertEqual(chosen["media"]["portrait"], "pic.png")
        with self.assertRaisesRegex(ValueError, "最多三行"):
            creator.personalize(d, order, "一\n二\n三\n四")
        with self.assertRaisesRegex(ValueError, "4～6"):
            creator.personalize(d, ["feel", "specific", "pattern"], "")
        with self.assertRaisesRegex(ValueError, "简介应为文字"):
            creator.personalize(d, order, 123)

    def test_write_draft_never_overwrites(self):
        path = self.root / "brief-new.json"
        d = real_brief(self.root / "media")
        creator.write_draft(path, d)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["agent"], d["agent"])
        with self.assertRaises(FileExistsError):
            creator.write_draft(path, d)


class TestFormSession(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_initial_brief_and_demo_rejection(self):
        folder = self.root / "source"
        d = real_brief(folder)
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        session = form.Session(self.root / "form", brief)
        self.assertEqual(session.initial["agent"], d["agent"])
        self.assertEqual(session.initial["selected"], d["selected"])
        self.assertEqual(session.initial["source"], "ai")
        self.assertTrue(session.initial["media"]["portrait"].startswith("data:image/png;base64,"))
        self.assertIn(session.initial["key"], session.drafts)

        d["demo"] = True
        demo = folder / "demo.json"
        demo.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "真实智能体"):
            form.Session(self.root / "demo-form", demo)

    def test_search_rank_and_personalized_inputs(self):
        folder = self.root / "source"
        d = real_brief(folder)
        d.pop("ai_recommended")
        payloads = []

        def rank(payload):
            payloads.append(payload)
            return ["specific", "feel", "pattern", "say"]

        def fake_lookup(query, target, chosen=None):
            target.mkdir(parents=True, exist_ok=True)
            draft = real_brief(target)
            draft.pop("ai_recommended")
            draft.update(agent="小禾的练习室", name="小禾")
            if query == "同名":
                if not chosen:
                    return {"matches": [{"name": "同名", "intro": "甲", "key": "a"},
                                        {"name": "同名", "intro": "乙", "key": "b"}]}
                self.assertEqual(chosen, "b")
            else:
                self.assertEqual(query, "小禾")
                self.assertIsNone(chosen)
            return {"draft": draft}

        with patch.object(form, "lookup", side_effect=fake_lookup):
            session = form.Session(self.root / "form", rank=rank)
            model = session.search({"agent": "小禾"})
            self.assertEqual(model["agent"], "小禾的练习室")
            self.assertEqual(model["selected"], ["specific", "feel", "pattern", "say"])
            self.assertEqual(model["source"], "ai")
            self.assertTrue(payloads)
            self.assertEqual(set(payloads[0]), {"agent", "intro", "topics", "prompts", "question", "options"})
            self.assertNotIn("photo", json.dumps(payloads[0], ensure_ascii=False))

            matches = session.search({"agent": "同名"})
            self.assertEqual(len(matches["matches"]), 2)
            chosen = session.search({"agent": "同名", "match": "b"})
            self.assertEqual(chosen["agent"], "小禾的练习室")

    def test_rank_preserves_manual_order(self):
        folder = self.root / "source"
        d = real_brief(folder)
        d.pop("ai_recommended")
        d["manual_order"] = True
        d["selected"] = ["feel", "specific", "pattern", "ask"]
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        def rank(payload):
            self.assertNotIn("portrait", json.dumps(payload, ensure_ascii=False))
            return ["specific", "feel", "pattern", "say"]

        session = form.Session(self.root / "form", brief, rank)
        self.assertEqual(session.initial["selected"], ["feel", "specific", "pattern", "ask"])
        self.assertEqual(session.initial["recommended"], ["specific", "feel", "pattern", "say"])
        self.assertEqual(session.initial["source"], "ai")

    def test_preview_confirmation_and_stale_revision(self):
        folder = self.root / "studio"
        d = real_brief(folder)
        d["answer"] = ""
        d["qa_edited"] = False
        session = form.Session(folder)
        m = session.register(folder,d)
        settings = session.submit({"key":m["key"],"selected":m["selected"]})
        self.assertTrue(settings["example"])
        request = dict(page=settings["page"],values=settings["values"])
        first = session.preview(request)
        self.assertIn("对话示例", first["html"])
        request["values"]["first"] = "新的标题"
        second = session.preview(request)
        self.assertIn("新的标题",second["html"])
        with self.assertRaisesRegex(ValueError, "变化"):
            session.export(dict(page=settings["page"],version=first["version"],confirm=True))
        with self.assertRaisesRegex(ValueError, "确认"):
            session.export(dict(page=settings["page"],version=second["version"]))
        request["values"]["footer"] = "免费体验 5 次"
        with self.assertRaisesRegex(ValueError, "未核实"):
            session.preview(request)

    def test_submit_saves_order_edits_bio_and_photo(self):
        folder = self.root / "source"
        d = real_brief(folder)
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        session = form.Session(self.root / "form", brief)
        key = session.initial["key"]
        result = session.submit({
            "key": key, "selected": ["specific", "feel", "pattern", "ask"],
            "bio": "第一行\n第二行", "edits": {"specific": "更懂你的处境"},
            "photo": photo_data()})
        saved_path = folder / result["saved"]
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["selected"], ["specific", "feel", "pattern", "ask"])
        self.assertEqual(saved["bio"], ["第一行", "第二行"])
        self.assertEqual(saved["custom"]["specific"][0], "更懂你的处境")
        self.assertTrue(saved["manual_order"])
        portrait = saved_path.parent / saved["media"]["portrait"]
        self.assertTrue(portrait.is_file())
        self.assertTrue(portrait.name.startswith("portrait-"))
        p.validate(saved)
        media = {key: p.read_image(folder, value, saved if key in ("intro_image", "avatar") else None)
                 for key, value in saved["media"].items() if value}
        card = p.build(saved, media)
        self.assertLess(card.index("更懂你的处境"), card.index("情绪有回应"))

    def test_submit_optional_photo_and_bio(self):
        folder = self.root / "source"
        d = real_brief(folder)
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        session = form.Session(self.root / "form", brief)
        result = session.submit({"key": session.initial["key"], "selected": d["selected"],
                                 "bio": "", "edits": {}, "photo": ""})
        saved = json.loads((folder / result["saved"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["bio"], [])
        self.assertEqual(saved["media"]["portrait"], "")
        p.validate(saved)

    def test_submit_rejects_bad_fields(self):
        folder = self.root / "source"
        d = real_brief(folder)
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        session = form.Session(self.root / "form", brief)
        key = session.initial["key"]
        base = {"key": key, "selected": d["selected"], "bio": "", "edits": {}, "photo": ""}
        cases = [
            ({**base, "key": "stale"}, "失效"),
            ({**base, "selected": ["feel", "specific", "pattern"]}, "4～6"),
            ({**base, "selected": ["feel", "feel", "specific", "pattern"]}, "4～6"),
            ({**base, "selected": ["feel", "specific", "pattern", "sources"]}, "能力"),
            ({**base, "bio": "一\n二\n三\n四"}, "最多三行"),
            ({**base, "edits": {"feel": "长" * 25}}, "宣传语"),
            ({**base, "edits": {"missing": "不能改"}}, "宣传语"),
            ({**base, "edits": {"feel": "按你的情况分析"}}, "不能重复"),
            ({**base, "photo": "not-a-data-url"}, "请上传照片"),
        ]
        for fields, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                session.submit(fields)
        with self.assertRaises((ValueError, OSError)):
            form.save_photo(folder, "data:image/png;base64," + base64.b64encode(b"not-image").decode())
        gif = io.BytesIO()
        Image.new("RGB", (32, 32), "#77553a").save(gif, format="GIF")
        with self.assertRaisesRegex(ValueError, "JPG、PNG 或 WebP"):
            form.save_photo(folder, "data:image/gif;base64," + base64.b64encode(gif.getvalue()).decode())

    def test_local_server_requires_token_origin_and_valid_action(self):
        folder = self.root / "source"
        d = real_brief(folder)
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        session = form.Session(self.root / "form", brief)
        with local_form(session) as (_, url):
            with self.assertRaises(HTTPError) as error:
                urlopen(url.replace("test-token", "wrong"), timeout=5)
            self.assertEqual(error.exception.code, 404)
            self.assertIn("生成智能体海报", urlopen(url, timeout=5).read().decode("utf-8"))
            origin = url.rsplit("/", 1)[0]
            body = json.dumps({"action": "save", "key": "stale"}).encode("utf-8")
            request = Request(url, data=body, headers={"Content-Type": "application/json",
                                                      "Origin": origin}, method="POST")
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)
            self.assertEqual(error.exception.code, 400)
            request = Request(url, data=body, headers={"Content-Type": "application/json"},
                              method="POST")
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)
            self.assertEqual(error.exception.code, 403)


class TestFormUI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.photo = image_file(self.root / "photo.png")

    def test_search_pick_edit_save_and_reset(self):
        work = self.root / "work"
        ranked = ["specific", "feel", "pattern", "say"]
        calls = []
        session = form.Session(work, rank=lambda payload: ranked)

        def fake_lookup(query, folder, chosen=None):
            calls.append((query, chosen))
            draft = real_brief(folder)
            draft.pop("ai_recommended")
            draft.update(agent="小禾的练习室", name="小禾")
            draft["annotations"] = [dict(target="intro_image",kind="quick",x=.36,y=.62,
                                         width=.30,height=.08,text="点此提问")]
            return {"draft": draft}

        with patch.object(form, "lookup", side_effect=fake_lookup), local_form(session) as (_, url):
            with browser_page(url) as (page, errors):
                page.locator("#agent").fill("小禾")
                page.locator("#lookup").click()
                page.locator("#chosen .row").first.wait_for()
                self.assertIn("AI 为你推荐了 4 条", page.locator("#hint").inner_text())
                self.assertEqual(page.locator("#agent").input_value(), "小禾的练习室")
                self.assertEqual(page.locator("#chosen .row").count(), 4)
                self.assertEqual(calls[0], ("小禾", None))

                page.locator("#chosen .row").nth(1).get_by_role(
                    "button", name="上移情绪有回应").click()
                self.assertEqual(page.locator("#chosen .row").first.locator("span").inner_text(),
                                 "情绪有回应")
                page.locator("#chosen .row").first.get_by_role(
                    "button", name="编辑情绪有回应").click()
                page.locator("#word").fill("更懂你的感受")
                page.locator("#edit").get_by_role("button", name="确定").click()
                self.assertEqual(page.locator("#chosen .row").first.locator("span").inner_text(),
                                 "更懂你的感受")

                page.locator("#chosen .row").last.locator('button[aria-label^="移除"]').click()
                self.assertIn("还需选择 1 条", page.locator("#notice").inner_text())
                self.assertTrue(page.locator("#save").is_disabled())
                page.locator("#more button", has_text="尽情追问没负担").click()
                self.assertFalse(page.locator("#save").is_disabled())

                page.locator("#photo").set_input_files(str(self.photo))
                page.locator("#photoButton img").wait_for()
                page.locator("#bio").fill("第一行\n第二行")
                page.locator("#save").click()
                page.wait_for_function(
                    "() => document.getElementById('notice').innerText.includes('已保存')")
                self.assertRegex(page.locator("#notice").inner_text(), r"brief-[a-f0-9]+\.json")

                files = list(work.rglob("brief-*.json"))
                self.assertEqual(len(files), 1)
                saved = json.loads(files[0].read_text(encoding="utf-8"))
                self.assertEqual(saved["selected"], ["feel", "specific", "pattern", "ask"])
                self.assertEqual(saved["bio"], ["第一行", "第二行"])
                self.assertEqual(saved["custom"]["feel"][0], "更懂你的感受")
                self.assertTrue(saved["manual_order"])
                self.assertTrue(saved["media"]["portrait"].startswith("portrait-"))
                self.assertTrue((files[0].parent / saved["media"]["portrait"]).is_file())
                p.validate(saved)

                page.wait_for_function("()=>!document.querySelector('#download').disabled", timeout=10000)
                self.assertTrue(page.locator("#compose").is_visible())
                page.locator("#field-first").fill("自己修改的标题")
                page.locator("#field-question").evaluate("(e)=>{e.value='改过文字了';e.dispatchEvent(new Event('input',{bubbles:true}))}")
                page.wait_for_function("()=>!document.querySelector('#download').disabled", timeout=10000)
                self.assertIn("自己修改的标题", page.frame_locator("#proof").locator("h1").inner_text())
                fonts = page.frame_locator("#proof").locator("article b").evaluate_all(
                    "els=>els.map(e=>{const s=getComputedStyle(e);return [s.fontSize,s.fontFamily,s.fontWeight].join('|')})")
                self.assertEqual(len(fonts), 4)
                self.assertEqual(len(set(fonts)), 1)
                self.assertEqual(page.frame_locator("#proof").locator(".quick-arrow").count(), 1)
                self.assertEqual(page.frame_locator("#proof").locator(".ring").count(), 1)
                with page.expect_download(timeout=25000) as event:
                    page.locator("#download").click()
                png = self.root / "received.png"
                event.value.save_as(png)
                with Image.open(png) as im:
                    self.assertEqual(im.size, (2160, 3840))
                page.locator("#back").click()
                page.locator("#agent").fill("另一位博主")
                self.assertEqual(page.locator("#photoButton img").count(), 0)
                self.assertEqual(page.locator("#bio").input_value(), "")
                self.assertTrue(page.locator("#editor").is_hidden())
                self.assertTrue(page.locator("#save").is_disabled())
                self.assertEqual(errors, [])

    def test_duplicate_matches_ask_user_to_choose(self):
        session = form.Session(self.root / "dup")

        def fake_lookup(query, folder, chosen=None):
            if not chosen:
                return {"matches": [{"name": "同名智能体", "intro": "第一个", "key": "first"},
                                    {"name": "同名智能体", "intro": "第二个", "key": "second"}]}
            self.assertEqual(chosen, "second")
            return {"draft": real_brief(folder)}

        with patch.object(form, "lookup", side_effect=fake_lookup), local_form(session) as (_, url):
            with browser_page(url) as (page, errors):
                page.locator("#agent").fill("同名")
                page.locator("#lookup").click()
                page.locator("#matches button").first.wait_for()
                self.assertEqual(page.locator("#matches button").count(), 2)
                self.assertIn("第二个", page.locator("#matches").inner_text())
                page.locator("#matches button").nth(1).click()
                page.locator("#chosen .row").first.wait_for()
                self.assertEqual(page.locator("#agent").input_value(), "小禾的练习室")
                self.assertEqual(page.locator("#matches button").count(), 0)
                self.assertEqual(errors, [])

    def test_initial_brief_restores_portrait_and_resets_on_new_agent(self):
        folder = self.root / "initial"
        d = real_brief(folder)
        brief = folder / "brief.json"
        brief.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        session = form.Session(self.root / "form", brief)
        with local_form(session) as (_, url):
            with browser_page(url) as (page, errors):
                page.locator("#chosen .row").first.wait_for()
                self.assertEqual(page.locator("#photoButton img").count(), 1)
                self.assertEqual(page.locator("#bio").input_value(), "练习者小禾\n沟通练习 3 年")
                self.assertEqual(page.locator("#chosen .row").count(), 4)
                self.assertIn("AI 为你推荐了 4 条", page.locator("#hint").inner_text())
                page.locator("#agent").fill("新的智能体")
                self.assertEqual(page.locator("#photoButton img").count(), 0)
                self.assertEqual(page.locator("#bio").input_value(), "")
                self.assertTrue(page.locator("#editor").is_hidden())
                self.assertTrue(page.locator("#save").is_disabled())
                self.assertEqual(errors, [])

    def test_publication_id_and_name_are_required(self):
        for invalid in ({}, {"name":"X"}, {"agentId":1}, {"agentId":"1&x=2","name":"X"},
                        {"agentId":True,"name":"X"}, {"agentId":"3","name":" "}):
            with self.assertRaises(ValueError):
                creator.publication_identity(invalid)
        with self.assertRaises(ValueError):
            form.Session(self.root, embedded=True)
        row, url = creator.publication_identity({"name":" A ", "agentId":25, "url":"https://example.org/"})
        self.assertEqual(row["name"], "A")
        self.assertEqual(url, creator.HOME + "pages/dialog/detail?agentId=25")

    def test_published_record_skips_lookup_and_locks_selection(self):
        d = real_brief(self.root / "bound")
        with patch.object(creator, "_open_profile", return_value={"draft":d}) as opened:
            self.assertEqual(creator.from_publication({"name":d["agent"],"agentId":1}, self.root), d)
            self.assertEqual(opened.call_args.kwargs["publication"][1], d["url"])
        with patch.object(form, "from_publication", side_effect=lambda ctx, folder: real_brief(folder)):
            session = form.Session(self.root, publication={"name":d["agent"], "agentId":1})
        with self.assertRaises(ValueError):
            session.search({"agent":"其他智能体"})
        with self.assertRaises(ValueError):
            session.register(self.root, d)
        self.assertTrue(session.initial["embedded"])
        self.assertEqual(session.initial["agent"], d["agent"])

    def test_embedded_publish_flow(self):
        folder = self.root / "published"
        d = real_brief(folder, portrait=False)
        brief = folder / "brief.json"
        creator.write_draft(brief, d)
        session = form.Session(self.root, brief, embedded=True)
        with local_form(session) as (_, url), browser_page(url) as (page, errors):
            page.set_default_timeout(12000)
            self.assertEqual(page.locator("#agent,#lookup,#search").count(), 0)
            self.assertEqual(page.locator("#publishedName").inner_text(), d["agent"])
            page.click("#generate")
            self.assertEqual(page.locator("#name").inner_text(), d["agent"])
            page.fill("#bio", "沟通练习")
            page.click("#returnPublish")
            page.click("#generate")
            self.assertEqual(page.locator("#bio").input_value(), "沟通练习")
            page.click("#save")
            page.locator("#download:enabled").wait_for()
            page.click("#back")
            page.click("#save")
            page.locator("#download:enabled").wait_for()
            with page.expect_download(timeout=30000) as saved:
                page.click("#download")
            with Image.open(saved.value.path()) as png:
                self.assertEqual(png.size, (2160,3840))
            final = json.loads(next(folder.glob("approved-*.json")).read_text(encoding="utf-8"))
            self.assertEqual((final["agent"],final["url"]), (d["agent"],d["url"]))
            self.assertEqual(page.url, url)
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
