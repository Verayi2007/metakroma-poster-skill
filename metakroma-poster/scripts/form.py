"""Single-user local form for the Skill. No deployment or account integration."""
import argparse
import base64
import io
import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import mkdtemp

from PIL import Image
from playwright.sync_api import Error

from creator import apply_recommendations, form_data, lookup, personalize, rank_input, write_draft
from poster import ROOT, require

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


class Session:
    """rank receives only the agent's public fields and eligible choices, never the uploaded portrait."""
    def __init__(self, root, initial=None, rank=None):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.drafts = {}
        self.rank = rank
        self.initial = None
        if initial:
            initial = initial.resolve()
            d = json.loads(initial.read_text(encoding="utf-8-sig"))
            require(not d["demo"], "请使用真实智能体稿件")
            self.initial = self.register(initial.parent, d)

    def register(self, folder, d):
        if self.rank and not d.get("ai_recommended"):
            apply_recommendations(d, self.rank(rank_input(d)))
        key = secrets.token_urlsafe(18)
        model = form_data(d, folder)
        self.drafts[key] = (folder, d)
        return dict(model, key=key)

    def search(self, fields):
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
        from poster import available
        pool = available(chosen)
        chosen["custom"] = dict(d["custom"])
        for k, value in edits.items():
            require(k in pool and isinstance(value, str) and 0 < len(value.strip()) <= 24, "请检查宣传语")
            chosen["custom"][k] = [value.strip(), pool[k][1]]
        require(len({available(chosen)[k][0] for k in chosen["selected"]}) == len(chosen["selected"]),
                "宣传语不能重复")
        chosen["media"]["portrait"] = save_photo(folder, fields.get("photo"))
        dest = folder / ("brief-" + secrets.token_hex(5) + ".json")
        write_draft(dest, chosen)
        print(f"已保存选稿 {dest}", flush=True)
        return {"saved": dest.name}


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
            self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; "
                             "img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path != "/" + token or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.reply({}, 404)
            initial = json.dumps(session.initial, ensure_ascii=False).replace("<", "\\u003c")
            self.reply(TEMPLATE.replace("/*CURRENT*/null", initial), html=True)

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
    parser.add_argument("--brief", type=Path, help="可选，载入已核对的智能体与 AI 推荐")
    parser.add_argument("--open", action="store_true", help="打开本机浏览器")
    a = parser.parse_args()
    token = secrets.token_urlsafe(24)
    session = Session(a.folder, a.brief)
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
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
