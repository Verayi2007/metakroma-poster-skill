"""Single-user local form for the Skill. No deployment or account integration."""
import argparse
import base64
import io
import hashlib
import json
import re
import copy
import threading
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import mkdtemp

from PIL import Image
from playwright.sync_api import Error

from creator import from_publication, apply_recommendations, form_data, lookup, personalize, rank_input, write_draft
from poster import (ROOT, LAYOUT, LIB, require, available, recommend, build, document, validate,
                    read_image, render, specialties, uri)

TEMPLATE = (ROOT / "assets/creator.html").read_text(encoding="utf-8")


def save_photo(folder, photo):
    if not photo:
        return ""
    require(isinstance(photo, str) and photo.startswith("data:image/"), "请上传照片")
    data = base64.b64decode(photo.partition(",")[2], validate=True)
    require(0 < len(data) <= 24 * 1024**2, "请上传 24 MB 以内的照片")
    with Image.open(io.BytesIO(data)) as im:
        require(im.format in {"JPEG", "PNG", "WEBP"} and im.width * im.height <= 36000000,
                "请使用 3600 万像素以内的 JPG、PNG 或 WebP")
        suffix = im.format.lower()
        im.verify()
    file = folder / f"portrait-{secrets.token_hex(6)}.{suffix}"
    file.write_bytes(data)
    return file.name



def editor_fields(d):
    name = d["name"]
    trial = d.get("trial")
    headline = d.get("headline") or [name + "的智慧，", "随时为你所用"]
    if not d.get("headline") and d["category"] == "exam" and name == d["agent"]:
        headline = [name + "，", "有问题随时问"]
    subtitle = ("基于" + name + "专属知识库，随时问，随时都有回应"
                if "knowledge" in d["capabilities"] else "把你的具体问题，告诉" + name + "的 AI")
    return {
        "first": headline[0], "second": headline[1], "subtitle": d["subtitle"] or subtitle,
        "topics": " · ".join(specialties(d)), "bio": "\n".join(d["bio"]),
        "question": d["question"], "answer": d["answer"], "topic": d.get("qa_topic", ""),
        "focus": d.get("answer_focus", ""),
        "footer": d.get("footer_text") or trial or ("扫码，和" + name + "的 AI 聊聊"),
        "hint": d.get("footer_hint") or ("扫一扫，跟" + name + "的 AI 聊聊　↗" if trial else "元知图　/　" + d["agent"]),
        "titles": [available(d)[k][0] for k in d["selected"]]
    }


def prepare_example(d):
    # Public profile lookup never spends an agent's trial allowance.
    if d["answer"].strip():
        return
    d["qa_example"] = True
    d["question"] = d["question"] or "我可以从哪里开始问？"
    if "冬令营" in d["agent"] + d["question"]:
        d["answer"] = ("你最想通过冬令营了解什么？如果想了解导师和研究方向，可以先看看有没有课题组交流。"
                       "如果要和期末复习抢时间，先把报名截止日、活动时间和考试安排放在一起比较。"
                       "你现在读大几？最犹豫的是时间安排，还是不知道选哪个营？")
    else:
        d["answer"] = ("可以先说说你的具体情况。你现在最拿不准的是哪一点？"
                       "把你的目标、已经试过的办法和最在意的事告诉我，我们可以从这里聊起。")


def edit_text(original, fields):
    d = copy.deepcopy(original)
    require(isinstance(fields, dict), "请检查文案")
    def value(key, limit, mandatory=False):
        result = fields.get(key)
        require(isinstance(result, str) and len(result) <= limit and (not mandatory or result.strip()),
                "请补全必填项并缩短过长的文案")
        return result.strip()
    d["headline"] = [value("first", 30, True), value("second", 30, True)]
    d["subtitle"] = value("subtitle", 64, True)
    d["bio"] = [x.strip() for x in value("bio", 90).splitlines() if x.strip()]
    d["topics"] = [x.strip() for x in re.split("[、·,，|｜]", value("topics", 64)) if x.strip()]
    d["hide_topics"] = not d["topics"]
    d["footer_text"] = value("footer", 55, True)
    d["footer_hint"] = value("hint", 55, True)
    d["qa_topic"] = value("topic", 12)
    if not d["media"].get("qa_image"):
        d["question"] = value("question", 180, True)
        d["answer"] = value("answer", 600, True)
        d["answer_focus"] = value("focus", 80)
    titles = fields.get("titles")
    require(isinstance(titles, list) and len(titles) == len(d["selected"]), "宣传语数量不一致")
    pool = available(d)
    for k, text in zip(d["selected"], titles):
        require(isinstance(text, str) and 0 < len(text.strip()) <= 24, "宣传语须为 1～24 字")
        d["custom"][k] = [text.strip(), pool[k][1]]
    return d


def poster_card(folder, d):
    validate(d)
    media = {k: read_image(folder, path, d if k in ("intro_image", "avatar") else None)
             for k, path in d["media"].items() if path}
    return build(d, media)


class Session:
    """rank receives only the agent's public fields and eligible choices, never the uploaded portrait."""
    def __init__(self, root, initial=None, rank=None, *, publication=None, embedded=False):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.drafts = {}
        self.pages = {}
        self.previews = {}
        self.lock = threading.Lock()
        self.rank = rank
        self.initial = None
        self.embedded = embedded or publication is not None
        require(not (initial and publication is not None), "发布资料和已有稿件只能选一个")
        require(not self.embedded or initial or publication is not None, "内嵌模式需要当前发布资料或已核对的稿件")
        if publication is not None:
            folder = Path(mkdtemp(dir=self.root, prefix="published-"))
            draft = from_publication(publication, folder)
            write_draft(folder / "brief.json", draft)
            self.initial = self.register(folder, draft)
        if initial:
            initial = initial.resolve()
            d = json.loads(initial.read_text(encoding="utf-8-sig"))
            require(not d["demo"], "请使用真实智能体稿件")
            self.initial = self.register(initial.parent, d)

    def register(self, folder, d):
        require(not self.embedded or not self.drafts, "发布页仅允许当前智能体")
        if self.embedded:
            require(d.get("agent", "").strip() and d.get("url") and d["media"].get("intro_image"),
                    "请先核对发布页智能体、体验链接和真实界面")
        # Keep compatible choices in older local drafts, drop retired subject-specific claims.
        d = copy.deepcopy(d)
        d["custom"] = {k:v for k,v in d["custom"].items() if k in LIB["map"]}
        pool = available(d)
        if any(k not in pool for k in d.get("ai_recommended", [])):
            d.pop("ai_recommended", None)
        kept = [k for k in d["selected"] if k in pool]
        if kept != d["selected"]:
            d["selected"] = list(dict.fromkeys(kept + recommend(d)))[:max(4, len(d["selected"]))]
        if self.rank and not d.get("ai_recommended"):
            apply_recommendations(d, self.rank(rank_input(d)))
        key = secrets.token_urlsafe(18)
        model = form_data(d, folder)
        self.drafts[key] = (folder, d)
        return dict(model, key=key, embedded=self.embedded)

    def search(self, fields):
        require(not self.embedded, "请返回发布页切换智能体")
        folder = Path(mkdtemp(dir=self.root, prefix="creator-"))
        result = lookup(fields.get("agent"), folder, fields.get("match"))
        if "matches" in result:
            return result
        return self.register(folder, result["draft"])

    def submit(self, fields):
        key = fields.get("key")
        require(isinstance(key, str) and key in self.drafts, "本次选择已失效，请重新搜索")
        folder, d = self.drafts[key]
        chosen = personalize(d, fields.get("selected"), fields.get("bio", ""))
        edits = fields.get("edits", {})
        require(isinstance(edits, dict), "请检查宣传语")
        pool = available(chosen)
        chosen["custom"] = dict(d["custom"])
        for k, value in edits.items():
            require(k in pool and isinstance(value, str) and 0 < len(value.strip()) <= 24, "请检查宣传语")
            chosen["custom"][k] = [value.strip(), pool[k][1]]
        require(len({available(chosen)[k][0] for k in chosen["selected"]}) == len(chosen["selected"]),
                "宣传语不能重复")
        chosen["media"]["portrait"] = save_photo(folder, fields.get("photo"))
        dest = folder / ("brief-" + secrets.token_hex(5) + ".json")
        prepare_example(chosen)
        write_draft(dest, chosen)
        print(f"已保存选稿 {dest}", flush=True)
        page = secrets.token_urlsafe(18)
        self.pages[page] = (folder, chosen)
        return dict(saved=dest.name, page=page, values=editor_fields(chosen),
                    example=bool(chosen.get("qa_example")), fixed=bool(chosen["media"].get("qa_image")))

    def preview(self, fields):
        page = fields.get("page")
        require(page in self.pages, "请先确认宣传语")
        folder, original = self.pages[page]
        d = edit_text(original, fields.get("values"))
        card = poster_card(folder, d)
        version = secrets.token_hex(12)
        with self.lock:
            self.previews[page] = (version, d, hashlib.sha256(card.encode()).digest())
        return {"version": version, "html": document(card)}

    def export(self, fields):
        page = fields.get("page")
        with self.lock:
            require(page in self.previews and fields.get("confirm") is True, "请先查看并确认当前海报")
            version, d, fingerprint = self.previews[page]
            require(version == fields.get("version"), "文案已变化，请等最新预览加载完成")
            folder, _ = self.pages[page]
            validate(d, final=True)
            card = poster_card(folder, d)
            require(hashlib.sha256(card.encode()).digest() == fingerprint, "素材已经更换，请重新预览")
            dest = folder / "output" / ("release-" + version)
            if not (dest / "poster.png").is_file():
                dest = render(d, card, folder / "output", True, version)
                write_draft(folder / ("approved-" + version + ".json"), d)
        return {"download": uri((dest / "poster.png").read_bytes())}


def page_html(initial):
    template = TEMPLATE
    if initial and initial.get("embedded"):
        before, rest = template.split("<!--lookup-start-->", 1)
        template = before + rest.split("<!--lookup-end-->", 1)[1]
    data = json.dumps(initial, ensure_ascii=False).replace("<", "\\u003c")
    return template.replace("/*LAYOUT*/null", LAYOUT.replace("async ()", "async (document)", 1)).replace("/*CURRENT*/null", data)


def handler(session, token):
    class LocalForm(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, status=200, html=False):
            raw = (data if html else json.dumps(data, ensure_ascii=False)).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-src 'self'; connect-src 'self'; "
                             "img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path != "/" + token or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.reply({}, 404)
            self.reply(page_html(session.initial), html=True)

        def do_POST(self):
            host = f"127.0.0.1:{self.server.server_port}"
            if (self.path != "/" + token or self.headers.get("Host") != host or
                    self.headers.get("Origin") != "http://" + host or
                    self.headers.get_content_type() != "application/json"):
                return self.reply({}, 403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                require(0 < size < 34 * 1024**2, "文件过大")
                fields = json.loads(self.rfile.read(size))
                require(isinstance(fields, dict), "请检查表单")
                if fields.get("action") == "search":
                    result = session.search(fields)
                elif fields.get("action") == "preview":
                    result = session.preview(fields)
                elif fields.get("action") == "export":
                    result = session.export(fields)
                else:
                    require(fields.get("action") == "save", "未知操作")
                    result = session.submit(fields)
                self.reply(result)
            except ValueError as exc:
                self.reply({"error":str(exc)}, 400)
            except (OSError, Error, KeyError, TypeError, Image.DecompressionBombError):
                self.reply({"error":"未能获取页面或处理图片，请检查名称、网络和照片后重试。"}, 400)
    return LocalForm


def main():
    parser = argparse.ArgumentParser(description="元知图海报选稿表单，只在本机运行")
    parser.add_argument("folder", type=Path, help="存放新稿件的工作目录")
    parser.add_argument("--publish", type=Path, help="从发布成功后的智能体资料 JSON 直接取图并内嵌选稿")
    parser.add_argument("--embedded", action="store_true", help="用 --brief 复现内嵌发布页，不搜索或切换智能体")
    parser.add_argument("--brief", type=Path, help="可选，载入已核对的智能体与 AI 推荐")
    parser.add_argument("--open", action="store_true", help="打开本机浏览器")
    a = parser.parse_args()
    token = secrets.token_urlsafe(24)
    context = json.loads(a.publish.read_text(encoding="utf-8-sig")) if a.publish else None
    if a.publish:
        require(isinstance(context, dict), "请提供有效的发布资料")
    session = Session(a.folder, a.brief, publication=context, embedded=a.embedded)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(session, token)) as server:
        url = f"http://127.0.0.1:{server.server_port}/{token}"
        print(url, flush=True)
        if a.open:
            webbrowser.open(url)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Error:
        sys.exit("当前发布页还不能读取完整界面，请在公开页就绪后重试。")
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
