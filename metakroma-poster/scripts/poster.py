"""Local-only poster compiler. All media paths are relative to the review file."""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import sys
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LIB = json.loads((ROOT / "assets/values.json").read_text(encoding="utf-8"))
CSS = (ROOT / "assets/warm.css").read_text(encoding="utf-8")
MEDIA = ("portrait", "logo", "avatar", "intro_image", "qa_image")
CAPS = {"knowledge", "followup", "context", "memory", "citations", "voice", "trial"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def init(path, category, demo):
    require(not path.exists(), f"文件已存在，请直接编辑或换路径：{path}")
    item = {
        "demo": demo, "category": category, "name": "", "agent": "", "url": "",
        "headline": [], "subtitle": "", "intro": "", "prompts": [],
        "agent_tags": [], "topics": [],
        "question": "", "answer": "", "bio": [], "trial": "",
        "capabilities": [], "selected": [], "custom": {}, "details": False,
        "style": "warm", "annotations": [],
        "media": {k: "" for k in MEDIA}
    }
    if demo:
        tags, question, answer = {
            "emotion": (["人际关系", "情绪困扰", "自我探索"],
                        "每次想拒绝，话到嘴边怎么又答应了？",
                        "回想最近那一次。你最担心的是对方失望，还是怕以后不好相处？下次可以先留一点时间，试着说「我看看安排，晚点答复你」。"),
            "exam": (["复习规划", "错题分析", "择校建议"],
                     "离考试只有两个月，怎么安排复习？",
                     "先看最近一套卷子。把失分的题分成没学过、没做熟、没看清三类，今天先挑两道没做熟的题重做。"),
            "consult": (["材料准备", "方案比较", "流程梳理"],
                        "有两个方案，我该怎么选？",
                        "先把预算、交付时间和你最担心的事写下来，逐条看看两个方案能满足哪些条件，还有哪些细节要追问。"),
            "general": (["时间管理", "任务拆分"],
                        "手上的事太多，该从哪件开始？",
                        "先找出今天到期的事，再看看谁在等你。把第一件事拆成十分钟能完成的一小步。"),
        }[category]
        item.update(name="小禾", agent="小禾的练习室", url="https://example.org/demo",
                    intro="你好，我是小禾的 AI。说说你想聊的事吧。", agent_tags=tags,
                    prompts=[question], question=question, answer=answer,
                    capabilities=["knowledge", "followup", "context"])
    item["selected"] = recommend(item)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def menu(d):
    profile = LIB["profiles"][d["category"]]
    entries = {**LIB["common"], **profile["features"]}
    for key, value in d["custom"].items():
        require(isinstance(value, list) and len(value) == 2, f"自定义项 {key} 需要标题和说明")
        entries[key] = value + entries.get(key, [])[2:]
    return {k: entries[k] for k in dict.fromkeys(profile["order"] + list(entries))}


def recommend(d):
    return [k for k, v in menu(d).items() if len(v) < 3 or v[2] in d["capabilities"]][:4]


def read_image(root, name):
    from PIL import Image
    require(isinstance(name, str) and not Path(name).is_absolute() and ":" not in name and
            not Path(name).drive and not name.startswith(("/", chr(92))), "素材须使用项目内相对路径")
    file = (root / name).resolve()
    require(file.is_relative_to(root) and file.is_file(), f"素材缺失或越界：{name}")
    require(file.stat().st_size <= 24 * 1024 * 1024, "单张素材不超过 24 MB")
    with Image.open(file) as im:
        require(im.format in {"JPEG", "PNG", "WEBP"} and im.width * im.height <= 36000000,
                "仅支持 3600 万像素以内的 JPG、PNG、WebP")
        mime = Image.MIME[im.format]
        im.verify()
    return uri(file.read_bytes(), mime)


def uri(data, mime="image/png"):
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def make_qr(url):
    import qrcode
    qr = qrcode.QRCode(border=4, box_size=10, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    require(qr.modules_count <= 65, "链接太长，请改用官方短链接")
    buf = io.BytesIO()
    qr.make_image().save(buf, format="PNG")
    return uri(buf.getvalue())


def specialties(d):
    """Prefer reviewed wording, then this agent's tags or an explicit specialty list."""
    for key in ("topics", "agent_tags"):
        raw = d.get(key, [])
        require(isinstance(raw, list) and all(isinstance(t, str) and t.strip() for t in raw),
                f"{key} 请填写非空短语列表")
        if raw:
            terms = list(dict.fromkeys(t.strip() for t in raw))
            require(key != "topics" or len(terms) <= 4, "擅长方向最多展示 4 项，请选出重点")
            return terms[:4]
    intro = d.get("intro", "")
    require(isinstance(intro, str), "intro 应为字符串")
    match = re.search(r"(?:^|[，。！？!?\n；;])\s*(?:我|本智能体)?擅长(?:方向|领域|话题|解答)?"
                      r"[：: \t]*([^。！？!?\n；;]+)", intro)
    if not match:
        return []
    words = re.split(r"等(?:方面的)?(?:问题|话题)?(?:[，,]|$)", match[1].strip())[0]
    terms = [t.strip() for t in re.split(r"[、·,，/|｜]", words) if t.strip()]
    # Long prose needs editorial review. Don't print sentence fragments as labels.
    if any(len(t) > 10 or re.search(r"不擅长|可以|欢迎|帮你|陪你", t) for t in terms):
        return []
    if len(terms) == 1 and not re.search(r"[：:]", match[0]):
        return []
    return list(dict.fromkeys(terms))[:4]


def validate(d):
    require(d["style"] == "warm", "当前仅支持 warm")
    require(isinstance(d["demo"], bool) and isinstance(d["details"], bool), "demo 和 details 必须为布尔值")
    require(d["category"] in LIB["profiles"], "请使用已定义的领域")
    specialties(d)
    require(isinstance(d["capabilities"], list) and set(d["capabilities"]) <= CAPS,
            "请检查 capabilities 能力字段")
    for k in ("name", "agent", "url", "question", "answer", "intro", "subtitle", "trial"):
        require(isinstance(d[k], str), f"{k} 应为字符串")
    for k in ("name", "agent", "question", "answer"):
        require(d[k].strip(), f"请填写 {k}")
    for k, limit in (("headline", 2), ("bio", 3), ("prompts", 4)):
        require(isinstance(d[k], list) and len(d[k]) <= limit and
                all(isinstance(x, str) and x.strip() for x in d[k]), f"检查 {k}，最多 {limit} 条")
    require(len(d["headline"]) in (0, 2), "标题请拆为两行")
    url = urlsplit(d["url"])
    require(url.scheme == "https" and url.hostname and not url.username and not url.password and
            not any(c.isspace() for c in d["url"]), "请提供实际智能体的 HTTPS 直达链接")
    require(d["demo"] or url.hostname not in {"example.com", "example.org", "example.net"}, "演示地址不能用于发布")
    require(not d["trial"] or "trial" in d["capabilities"], "体验文案须先核实 trial")
    require(isinstance(d["selected"], list) and 4 <= len(d["selected"]) <= 6
            and len(set(d["selected"])) == len(d["selected"]), "选择 4～6 条不同的宣传语，按展示顺序填写")
    items = menu(d)
    titles = set()
    for key in d["selected"]:
        require(key in items, f"未知宣传语 {key}")
        title, desc, *need = items[key]
        require(not need or need[0] in d["capabilities"], f"请先核实 {key} 对应的能力或换一条")
        require(isinstance(title, str) and title.strip() and title.strip() not in titles and
                isinstance(desc, str), f"请检查标题和说明 {key}")
        titles.add(title.strip())
    require(set(d["media"]) <= set(MEDIA), "存在未知素材字段")
    require(len(d["annotations"]) <= 3, "最多三个标记")
    for a in d["annotations"]:
        require(a["target"] in ("intro_image", "qa_image") and d["media"].get(a["target"]),
                "标记需要对应的实际截图")
        require(0 <= a["x"] <= 1 and 0 <= a["y"] <= 1 and 1 <= len(a["text"]) <= 9,
                "标记坐标为 0～1，文字最多 9 字")
        require(a.get("kind") in ("quick", "source", "detail"), "请指定标记类型")
        if a["kind"] == "source":
            require("citations" in d["capabilities"] and a["target"] == "qa_image",
                    "引用标记需要实际问答图和已核实的引用")


def sunlight():
    rays = "".join(f'<path transform="rotate({i * 18 - 90} 160 178)" d="M160 61V{24 + i%2*18}"/>'
                   for i in range(11))
    return f"""<div class="sun"><svg viewBox="0 0 320 285">
    <circle cx="160" cy="178" r="92" fill="#ffbf36"/>
    <g stroke="#fffdf0" stroke-width="8" stroke-linecap="round" fill="none">{rays}
    <path d="M14 213 Q80 169 161 208 T309 200M53 244 Q108 217 162 240 T272 242"/>
    </g></svg></div>"""


def value_icon(key):
    shapes = {
        "heart": "M3 12C0 2 9 1 12 6C16 0 24 4 22 11Q20 16 12 21Q6 17 4 14M1 12H8L10 9L13 14L15 11H23",
        "chat": "M4 3H20Q23 3 23 6V15Q23 18 20 18H11L5 22V18Q1 18 1 15V6Q1 3 4 3ZM6 8H17M6 12H13",
        "history": "M2 3V9H8M2 9A10 10 0 1 1 2 14M12 6V12L16 14",
        "link": "M10 14A5 5 0 0 1 10 7L14 3A5 5 0 0 1 21 10L18 13M14 10A5 5 0 0 1 14 17L10 21A5 5 0 0 1 3 14L6 11",
        "search": "M18 10A8 8 0 1 1 2 10A8 8 0 1 1 18 10M16 16L22 22",
        "check": "M20 12V19Q20 22 17 22H5Q2 22 2 19V6Q2 3 5 3H14M7 11L11 15L22 3",
        "voice": "M2 10V15M7 6V18M12 2V22M17 7V17M22 10V14",
        "spark": "M12 1Q12 11 23 12Q12 13 12 23Q11 13 1 12Q11 11 12 1Z",
    }
    kinds = {
        "heart": ("feel", "relate", "low"), "chat": ("specific", "say", "understand", "now"),
        "history": ("ask", "context", "memory"), "link": ("sources",),
        "search": ("find", "check", "pattern", "mistake", "school", "compare"),
        "check": ("action", "prepare", "plan", "risk"), "voice": ("voice",),
    }
    icon = next((k for k, group in kinds.items() if key in group), "spark")
    return f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{shapes[icon]}"/></svg>'


def line_breaks(desc):
    """When two short lines fit, break at punctuation instead of inside a word."""
    if "\n" in desc or len(desc) <= 13:
        return desc
    positions = [i + 1 for i, c in enumerate(desc) if c in "，。！？、" and max(i+1, len(desc)-i-1) <= 13]
    if not positions:
        return desc
    split = min(positions, key=lambda pos: abs(len(desc) - 2 * pos))
    return desc[:split] + "\n" + desc[split:]


def build(d, media):
    e = escape
    name, agent = e(d["name"]), e(d["agent"])
    qr = f'<img class="qr" alt="体验二维码" src="{make_qr(d["url"])}">'
    logo = f'<img class="logo" alt="元知图" src="{media["logo"]}">' if "logo" in media else '<b class="logo">元知图</b>'
    avatar = f'<img class="avatar" src="{media["avatar"]}">' if "avatar" in media else f'<i class="avatar">{e(d["name"][0])}</i>'
    title1, title2 = map(e, d["headline"] or [d["name"] + "的智慧，", "随时为你所用"])
    sub = e(d["subtitle"] or ("基于" + d["name"] + "专属知识库，随时问，随时都有回应"
                               if "knowledge" in d["capabilities"] else "把你的具体问题，告诉" + d["name"] + "的 AI"))
    trial = e(d["trial"] or "扫码，和" + d["name"] + "的 AI 聊聊")
    topics = " · ".join(map(e, specialties(d)))
    specialty = f'<div class="specialty"><b>擅长方向</b><span>{topics}</span></div>' if topics else ""
    contact = f"扫一扫，跟{name}的 AI 聊聊　↗" if d["trial"] else f"元知图　/　{agent}"
    bio = "<br>".join(map(e, d["bio"]))
    portrait = "portrait" in media
    profile = (f'<div class="portrait"><img src="{media["portrait"]}"><div><b>{name}</b>{bio}</div></div>'
               if portrait else f'<div class="brief">{bio}</div>' if bio else sunlight())
    def shot(key):
        marks = "".join(f'<span class="pin" data-x="{a["x"]}" data-y="{a["y"]}">{e(a["text"])}</span>'
                        for a in d["annotations"] if a["target"] == key)
        return f'<div class="shot"><img src="{media[key]}">{marks}</div>'
    questions = "".join(f'<span>{e(x)}</span>' for x in d["prompts"])
    intro = (shot("intro_image") if "intro_image" in media else
             f'<div class="bar">{avatar}<b>{agent}</b></div><div class="prompts">{questions}</div>'
             + (f'<div class="greet">{e(d["intro"])}</div>' if d["intro"] else ""))
    qa = (shot("qa_image") if "qa_image" in media else
          f'<div class="ask">{e(d["question"])}</div><div class="answer">{avatar}<div>{e(d["answer"])}</div></div>')
    label = "问答节选" if "qa_image" in media else "对话排版示意"
    if d["demo"]:
        label = "虚构问答示例"
    panel = f'<div class="conversation"><div class="tag">{label}</div>{qa}</div>'
    library = menu(d)
    points = ""
    for key in d["selected"]:
        title, desc = library[key][:2]
        caption = f'<small>{e(line_breaks(desc))}</small>' if d["details"] and desc else ""
        points += f'<article>{value_icon(key)}<div><b>{e(title)}</b>{caption}</div></article>'
    card = f"""<main class="poster"><header>{logo}<span>{agent} · AI 智能体</span></header>
    <div class="hero"><h1>{title1}<br><em>{title2}</em></h1><p>{sub}</p>{specialty}</div>{profile}
    <section><div class="screen">{intro}{panel}</div>
    <aside class="n{len(d['selected'])} {'detail' if d['details'] else ''}">{points}</aside></section>
    <footer><div><b>{trial}</b><p>{contact}</p></div>{qr}</footer></main>"""
    return card


def document(body, stamp=""):
    badge = f'<div class="stamp">{escape(stamp)}</div>' if stamp else ""
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'">'
            '<title>元知图海报</title><style>' + CSS + '</style><body>'
            + body.replace("</main>", badge + "</main>") + "</body></html>")


LAYOUT = """async () => {
    await document.fonts.ready;
    await Promise.all(Array.from(document.images, x => x.decode()));
    for (const tag of document.querySelectorAll('.pin')) {
        const box = tag.parentElement, img = box.querySelector('img');
        const x = img.offsetLeft + (+tag.dataset.x * img.width), y = +tag.dataset.y * img.height;
        const right = x + tag.offsetWidth + 38 < box.clientWidth;
        tag.classList.add(right ? 'right' : 'left');
        tag.style.left = (right ? x + 31 : x - tag.offsetWidth - 31) + 'px';
        tag.style.top = Math.max(0, Math.min(y - tag.offsetHeight/2, img.height-tag.offsetHeight)) + 'px';
    }
    const bad = [];
    for (const el of document.querySelectorAll('main, header, header span, .hero, h1, .specialty, .brief, .portrait div, .screen, aside, article, .conversation, footer, footer>div, .shot')) {
        if((!el.matches("h1") && el.scrollHeight > el.clientHeight+2) || el.scrollWidth > el.clientWidth+2)
            bad.push(el.className || el.tagName);
    }
    for(const el of document.querySelectorAll('.shot img')){
        if(el.width < el.parentElement.clientWidth * 0.65) bad.push('截图过长，请按内容截取');
    }
    for (const el of document.querySelectorAll('.pin')) {
        if(el.offsetLeft < 0 || el.offsetLeft + el.offsetWidth > el.parentElement.clientWidth)
            bad.push('标记溢出');
    }
    return Array.from(new Set(bad));
}"""


def check_qr(file, url):
    import cv2
    import numpy as np
    im = cv2.imdecode(np.frombuffer(file.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = im.shape[:2]
    region = im[-h // 4:, -w // 3:]
    decoder = cv2.QRCodeDetector()
    for crop in (region, cv2.resize(region, None, fx=.65, fy=.65)):
        if decoder.detectAndDecode(crop)[0] == url:
            return
    raise ValueError(f"二维码回读失败：{file.name}，请检查入口或使用更短的官方链接")


def render(d, card, out, final, ident):
    from playwright.sync_api import sync_playwright
    from tempfile import TemporaryDirectory
    stamp = "虚构示例 · 不可发布" if d["demo"] else ""
    if not final:
        stamp = ("虚构示例 · " if d["demo"] else "") + "待确认 " + ident
    target = out / (("release-" if final else "preview-") + ident)
    out.mkdir(parents=True, exist_ok=True)
    require(not target.exists(), f"该版已生成：{target}，可直接复用或指定新 --out")
    with TemporaryDirectory(dir=out) as temp, sync_playwright() as pw:
        work = Path(temp)
        options = {}
        chrome = os.environ.get("POSTER_BROWSER") or shutil.which("google-chrome") or shutil.which("chromium")
        if not chrome:
            chrome = next((str(Path(os.environ[k]) / "Google/Chrome/Application/chrome.exe")
                           for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
                           if k in os.environ and (Path(os.environ[k]) / "Google/Chrome/Application/chrome.exe").exists()), None)
        if chrome:
            options["executable_path"] = chrome
        browser = pw.chromium.launch(**options)
        try:
            page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=2, locale="zh-CN")
            page.route("**/*", lambda route: route.abort())
            page.set_content(document(card, stamp))
            bad = page.evaluate(LAYOUT)
            require(not bad, f"排版超出范围：{bad}。请缩短对应文字或调整截图。")
            poster = work / "poster.png"
            page.locator("main").screenshot(path=str(poster), scale="device" if final else "css")
            check_qr(poster, d["url"])
        finally:
            browser.close()
        target.mkdir()
        poster.rename(target / poster.name)
    return target


def main():
    parser = argparse.ArgumentParser(description="元知图 · 从博主资料到海报")
    parser.add_argument("command", choices=("init", "choices", "preview", "export"))
    parser.add_argument("brief", type=Path)
    parser.add_argument("--category", choices=LIB["profiles"], default="emotion")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--confirm", help="博主确认的预览编号")
    a = parser.parse_args()
    path = a.brief.resolve()
    if a.command == "init":
        init(path, a.category, a.demo)
        print(path)
        return
    d = json.loads(path.read_text(encoding="utf-8-sig"))
    # Older briefs can still be used without reading any retired assets.
    d.pop("channels", None)
    d.pop("lookup", None)
    d["media"].pop("side", None)
    if a.command == "choices":
        print("擅长方向", " · ".join(specialties(d)) or "待从当前智能体提炼，无依据则隐藏")
        items = menu(d)
        print("推荐顺序", " → ".join(items[k][0] for k in recommend(d)))
        for n, (k, (title, desc, *needs)) in enumerate(items.items(), 1):
            hint = f" [待核实 {needs[0]}]" if needs and needs[0] not in d["capabilities"] else ""
            print(f"{n:02}. {title}　{desc}{hint}　({k})")
        return
    validate(d)
    media = {k: read_image(path.parent, v) for k, v in d["media"].items() if v}
    card = build(d, media)
    revision = document(card) + LAYOUT + json.dumps(d, ensure_ascii=False, sort_keys=True)
    ident = hashlib.sha256(revision.encode()).hexdigest()[:12]
    out = (a.out or path.parent / "output").resolve()
    final = a.command == "export"
    preview = out / ("preview-" + ident)
    if final:
        require(a.confirm == ident and (preview / "poster.png").is_file(),
                "缺少该版本的预览或确认编号不符，请重新预览并获确认")
    print(render(d, card, out, final, ident))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, ImportError) as exc:
        sys.exit(f"无法生成：{exc}")
