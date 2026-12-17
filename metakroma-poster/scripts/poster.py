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


def new_brief(category, demo=False):
    item = {
        "demo": demo, "category": category, "name": "", "agent": "", "url": "",
        "headline": [], "subtitle": "", "intro": "", "prompts": [],
        "agent_tags": [], "topics": [],
        "question": "", "answer": "", "bio": [], "trial": "",
        "capabilities": [], "selected": [], "custom": {},
        "qa_topic": "", "qa_edited": False, "answer_focus": "",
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
    return item


def init(path, category, demo):
    require(not path.exists(), f"文件已存在，请直接编辑或换路径：{path}")
    item = new_brief(category, demo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def menu(d):
    profile = LIB["profiles"][d["category"]]
    entries = {**LIB["common"], **profile["features"]}
    for key, value in d["custom"].items():
        require(isinstance(value, list) and len(value) == 2, f"自定义项 {key} 需要标题和说明")
        entries[key] = value + entries.get(key, [])[2:]
    return {k: entries[k] for k in dict.fromkeys(profile["order"] + list(entries))}


def eligible(d, need):
    if need == "five":
        return "trial" in d["capabilities"] and d.get("free_count") == 5
    return need in d["capabilities"]


def available(d):
    return {k: v for k, v in menu(d).items() if len(v) < 3 or eligible(d, v[2])}


def check_order(d, order):
    require(isinstance(order, list) and 4 <= len(order) <= 6 and
            all(isinstance(key, str) and key in available(d) for key in order) and
            len(set(order)) == len(order), "请选择 4～6 条不同且符合当前智能体能力的宣传语")
    return list(order)


def recommend(d):
    # The Skill or the host can provide a model-ranked shortlist. Never change a manual selection here.
    if "ai_recommended" in d:
        return check_order(d, d["ai_recommended"])
    pool = available(d)
    context = " ".join([d.get("agent", ""), d.get("intro", ""), *d.get("agent_tags", []),
                        *d.get("prompts", []), d.get("question", "")])
    preferred = []
    if d["category"] == "emotion":
        preferred = ["feel", "specific", "ask", "sources"]
        if re.search("开口|说服|拒绝|沟通", context):
            preferred[1] = "say"
        elif re.search("反复|依恋|内耗|自恋|创伤|原生家庭|NPD", context, re.I):
            preferred[1] = "pattern"
    elif d["category"] == "exam":
        preferred = ["student", "now_answer", "find_topic", "ask_why", "library", "free_real"]
    elif d["category"] == "consult":
        preferred = ["consult_fit", "sources", "now", "ask_deeper", "context"]
    if re.search("视频|哪一期", context):
        preferred.insert(0, "find_video")
    if re.search("讲解|朗读|听力|语音", context):
        preferred.insert(0, "voice_known")
    if "free_five" in pool:
        preferred.insert(3, "free_five")
    groups, order = set(), []
    for key in preferred + list(pool):
        if key not in pool:
            continue
        concept = LIB["map"].get(key, key)
        if concept not in groups:
            order.append(key)
            groups.add(concept)
        if len(order) >= (6 if len(preferred) >= 6 else 5):
            break
    if len(order) < 4:
        order = list(dict.fromkeys(order + list(pool)))[:4]
    return check_order(d, order)


def shot_digest(d, data):
    return hashlib.sha256((d["agent"] + "\n" + d["url"]).encode() + data).hexdigest()[:12]


def read_image(root, name, agent=None):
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
    data = file.read_bytes()
    if agent and re.fullmatch(r"(?:intro|avatar)-[a-f0-9]{12}\.png", file.name):
        require(file.stem.split("-")[1] == shot_digest(agent, data),
                "自动截图与当前智能体或入口不匹配，请重新取图")
    return uri(data, mime)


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


def validate(d, final=False):
    require(d["style"] == "warm", "当前仅支持 warm")
    require(isinstance(d["demo"], bool) and isinstance(d.get("qa_edited", False), bool),
            "demo 和 qa_edited 必须为布尔值")
    require(d["demo"] or d["media"].get("intro_image"),
            "缺少当前智能体的真实界面截图。请先运行 capture.py 或提供已核对的 intro_image")
    require(isinstance(d.get("qa_topic", ""), str) and len(d.get("qa_topic", "")) <= 12,
            "问答主题请控制在 12 字以内")
    focus = d.get("answer_focus", "")
    require(isinstance(focus, str) and (not focus or
            (not d["media"].get("qa_image") and focus in d["answer"])),
            "answer_focus 须来自文字节选。若使用问答截图，请直接标记截图")
    require(not d.get("qa_edited") or not d["media"].get("qa_image"),
            "AI 整理过的节选请清空 qa_image，使用问答文字与真实头像排版")
    if not d["demo"] and not d["media"].get("qa_image"):
        require(d["media"].get("avatar"),
                "文字问答节选需要当前智能体真实头像，请从原界面提取并填写 media.avatar")
    if d.get("source_example"):
        require(not final,
                "引用图标示意待核实的样稿仅用于参考预览。正式稿请核对引用能力或调整宣传语")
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
        require(not need or eligible(d, need[0]) or (key == "sources" and d.get("source_example")),
                f"请先核实 {key} 对应的能力或换一条")
        require(isinstance(title, str) and title.strip() and title.strip() not in titles and
                isinstance(desc, str), f"请检查标题和说明 {key}")
        titles.add(title.strip())
    for copy_line in [*d["headline"], d["subtitle"], d.get("footer_text", ""), d.get("footer_hint", ""),
                      d["trial"], *titles]:
        if re.search(r"免费.{0,6}[5五]\s*次|[5五]\s*次.{0,6}免费", copy_line):
            require(eligible(d, "five"), "当前页面未核实 5 次免费额度，请改为不带次数的体验文案")
    require(set(d["media"]) <= set(MEDIA), "存在未知素材字段")
    require(len(d["annotations"]) <= 3, "最多三个标记")
    for target in ("intro_image", "qa_image"):
        require(sum(a["kind"] == "quick" and a["target"] == target for a in d["annotations"]) <= 1,
                "每张截图请只圈选一个快捷问题")
    for a in d["annotations"]:
        require(a["target"] in ("intro_image", "qa_image") and d["media"].get(a["target"]),
                "标记需要对应的实际截图")
        require(0 <= a["x"] <= 1 and 0 <= a["y"] <= 1 and 1 <= len(a["text"]) <= 9,
                "标记坐标为 0～1，文字最多 9 字")
        require(a.get("kind") in ("quick", "source", "detail"), "请指定标记类型")
        if "width" in a:
            require(0 < a["width"] <= a["x"] and 0 < a.get("height", .075) <= 1,
                    "圈选范围请用截图中的实际宽高比例，x 对应右边缘")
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
    if key not in ("feel", "specific", "ask", "sources"):
        key = {"instant":"now", "search":"find", "personal":"specific", "continuity":"context",
               "cost":"check", "dialogue":"ask", "connection":"feel", "knowledge":"search",
               "citations":"sources", "voice":"voice", "trial":"prepare"}.get(LIB["map"].get(key), key)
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


def answer_actions():
    # Match the MetaKroma excerpt's existing action row. These are static icons.
    thumb = "M3 21V10H7L10 3Q11 1 13 3V9H19Q22 9 21 12L19 20Q19 21 17 21ZM7 10V21"
    return f"""<div class="actions" aria-hidden="true">
    <svg viewBox="0 0 24 24"><path d="{thumb}"/></svg>
    <svg viewBox="0 0 24 24"><path transform="rotate(180 12 12)" d="{thumb}"/></svg>
    <svg viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/>
    <path d="M7 17H5Q3 17 3 15V5Q3 3 5 3H15Q17 3 17 5V7"/></svg><span>复制</span>
    <svg viewBox="0 0 24 24"><path d="M3 19Q3 9 14 8V4L22 12L14 20V15Q7 14 3 19Z"/></svg></div>"""


def build(d, media):
    e = escape
    name, agent = e(d["name"]), e(d["agent"])
    qr = f'<img class="qr" alt="体验二维码" src="{make_qr(d["url"])}">'
    logo = f'<img class="logo" alt="元知图" src="{media["logo"]}">' if "logo" in media else '<b class="logo">元知图</b>'
    avatar = f'<img class="avatar" src="{media["avatar"]}">' if "avatar" in media else f'<i class="avatar">{e(d["name"][0])}</i>'
    title1, title2 = map(e, d["headline"] or [d["name"] + "的智慧，", "随时为你所用"])
    sub = e(d["subtitle"] or ("基于" + d["name"] + "专属知识库，随时问，随时都有回应"
                               if "knowledge" in d["capabilities"] else "把你的具体问题，告诉" + d["name"] + "的 AI"))
    trial = e(d.get("footer_text") or d["trial"] or "扫码，和" + d["name"] + "的 AI 聊聊")
    topics = "" if d.get("hide_topics") else " · ".join(map(e, specialties(d)))
    specialty = f'<div class="specialty"><b>擅长方向</b><span>{topics}</span></div>' if topics else ""
    contact = f"扫一扫，跟{name}的 AI 聊聊　↗" if d["trial"] else f"元知图　/　{agent}"
    bio = "<br>".join(map(e, d["bio"]))
    contact = e(d.get("footer_hint") or contact) if d.get("footer_hint") else contact
    if "，" in trial and (d["trial"] or d.get("footer_text")):
        lead, tail = trial.split("，", 1)
        trial = f"<em>{lead}</em>，{tail}"
    portrait = "portrait" in media
    if portrait and d["bio"] and d["name"] in d["bio"][0]:
        bio = "<br>".join(map(e, d["bio"][1:]))
        byline = e(d["bio"][0])
    else:
        byline = name
    profile = (f'<div class="portrait"><img src="{media["portrait"]}"><div><b>{byline}</b>{bio}</div></div>' + sunlight()
               if portrait else f'<div class="brief">{bio}</div>' if bio else sunlight())
    def shot(key):
        marks = "".join(f'<span class="pin {a["kind"]}" data-x="{a["x"]}" data-y="{a["y"]}" '
                        f'data-width="{a.get("width", 0)}" data-height="{a.get("height", .075)}">{e(a["text"])}</span>'
                        for a in d["annotations"] if a["target"] == key)
        return f'<div class="shot"><img src="{media[key]}">{marks}</div>'
    questions = "".join(f'<span>{e(x)}</span>' for x in d["prompts"])
    intro = (shot("intro_image") if "intro_image" in media else
             f'<div class="bar">{avatar}<b>{agent}</b></div><div class="prompts">{questions}</div>'
             + (f'<div class="greet">{e(d["intro"])}</div>' if d["intro"] else ""))
    focus = d.get("answer_focus")
    response = e(d["answer"])
    if focus:
        response = response.replace(e(focus), f'<mark>{e(focus)}</mark>', 1)
    if not d["demo"] and "qa_image" not in media:
        require("avatar" in media, "文字节选缺少当前智能体真实头像")
        # The circled symbol is an instructional overlay, never a clickable PNG.
        guide = (f'<span class="source-guide"><i>{value_icon("sources")}</i>'
                 '<svg viewBox="0 0 62 28"><path d="M59 17Q34 26 4 13M16 5L4 13L14 24"/></svg>'
                 f'<b>点击查看{name}原话</b></span>')
        response += guide + answer_actions()
    qa = (shot("qa_image") if "qa_image" in media else
          f'<div class="ask">{e(d["question"])}</div><div class="answer">{avatar}<div>{response}</div></div>')
    label = (e(d["qa_topic"]) + " · " if d.get("qa_topic") else "") + "问答节选"
    if d.get("qa_edited"):
        label += " · AI 整理"
    if d.get("source_example") or "qa_image" not in media:
        label += " · 引用图标示意"
    if d.get("qa_example"):
        label = (e(d["qa_topic"]) + " · " if d.get("qa_topic") else "") + "对话示例 · 引用图标示意"
    if d["demo"]:
        label = "虚构问答示例"
    panel = f'<div class="conversation"><div class="tag">{label}</div>{qa}</div>'
    library = menu(d)
    points = ""
    for key in d["selected"]:
        title = library[key][0]
        points += f'<article>{value_icon(key)}<b>{e(title)}</b></article>'
    card = f"""<main class="poster"><header>{logo}<span>{agent} · AI 智能体</span></header>
    <div class="hero"><h1>{title1}<br><em>{title2}</em></h1><p>{sub}</p>{specialty}</div>{profile}
    <section><div class="screen">{intro}{panel}</div>
    <aside class="n{len(d['selected'])}">{points}</aside></section>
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
    // All benefit headings share the size needed by the longest line.
    const titles = Array.from(document.querySelectorAll("aside article b"));
    if (titles.length) {
        const css = document.defaultView.getComputedStyle(titles[0]);
        let size = parseInt(css.fontSize);
        for (const t of titles) t.style.whiteSpace = "nowrap";
        while(size > 34 && titles.some(t=>t.scrollWidth > t.clientWidth + 1)) {
            size--;
            for (const t of titles) t.style.fontSize = size + "px";
        }
        for (const t of titles) t.style.whiteSpace = "normal";
    }
    for (const title of document.querySelectorAll("h1, header span, .hero p")) {
        const min = title.matches("h1") ? 58 : 21;
        title.style.whiteSpace = "nowrap";
        for(let n = parseInt(getComputedStyle(title).fontSize); n > min && title.scrollWidth > title.clientWidth+1; )
            title.style.fontSize = (--n) + "px";
        if (title.scrollWidth > title.clientWidth+1 && !title.matches("h1")) title.style.whiteSpace = "";
    }
    const shots = Array.from(document.querySelectorAll('.shot img'));
    const screen = document.querySelector('.screen');
    // The row can contain other questions. Reserve a narrow strip above the
    // selected button for the leader instead of drawing over its neighbours.
    const gap = 42;
    for (const box of document.querySelectorAll('.shot:has(.pin.quick)')) {
        if (Number(box.querySelector('.quick').dataset.width)>0) box.style.paddingBottom=gap+'px';
    }
    if(shots.length && screen.scrollHeight > screen.clientHeight + 1){
        const total = shots.reduce((n, img) => n + img.height, 0);
        const scale = Math.max(.1, 1 - (screen.scrollHeight - screen.clientHeight + 2) / total);
        for (const img of shots) img.style.width = (img.width * scale) + 'px';
    }
    for (const tag of document.querySelectorAll('.pin')) {
        const box = tag.parentElement, img = box.querySelector('img:not(.tail)');
        const x = img.offsetLeft + (+tag.dataset.x * img.width);
        let y = +tag.dataset.y * img.height;
        const width = +tag.dataset.width * img.width;
        const height = +tag.dataset.height * img.height;
        const quick = width && tag.classList.contains('quick');
        if(quick){
            const cut = Math.max(0, Math.floor(y - height/2 - 4));
            const tail = img.cloneNode();
            tail.className="tail";
            tail.setAttribute("aria-hidden", "true");
            Object.assign(tail.style, {position:"absolute", top:gap+"px", left:img.offsetLeft+"px",
                         width:img.width+"px", clipPath:"inset("+cut+"px 0 0)"});
            img.style.clipPath = "inset(0 0 "+(img.height-cut)+"px)";
            box.prepend(tail);
            y += gap;
            const anchor = x - width/2, label = tag.offsetWidth;
            const flip = anchor+label+65 > box.clientWidth - 6;
            const side = flip ? -1 : 1;
            tag.style.left=(flip ? anchor-label-57 : anchor+57)+"px";
            tag.style.top=(cut+2)+"px";
            const arrow=document.createElementNS("http://www.w3.org/2000/svg","svg");
            arrow.setAttribute("viewBox","0 0 54 35");
            arrow.setAttribute("class","quick-arrow");
            arrow.innerHTML='<path d="M51 6Q21 5 4 31M5 18L4 31L17 27"/>';
            Object.assign(arrow.style,{left:(anchor+(side===1?0:-54))+"px",
                        top:(cut+7)+"px", transform:"scaleX("+side+")"});
            box.appendChild(arrow);
        }
        if(width){
            const ring = document.createElement("span");
            ring.className = "ring";
            Object.assign(ring.style, {left:(x-width)+"px",top:(y-height/2)+"px",
                                       width:width+"px",height:height+"px"});
            box.appendChild(ring);
        }
        if(quick)continue;
        const right = x + tag.offsetWidth + 51 < box.clientWidth;
        tag.classList.add(right ? 'right' : 'left');
        tag.style.left = (right ? x + 31 : x - width - tag.offsetWidth - 31) + 'px';
        const lifted = tag.classList.contains("quick") && y > 85;
        if(lifted) tag.classList.add("lifted");
        tag.style.top = Math.max(0, Math.min(y - tag.offsetHeight/2 - (lifted ? 65 : 0), img.height-tag.offsetHeight)) + 'px';
    }
    const bad = [];
    for (const el of document.querySelectorAll('main, header, header span, .hero, h1, .specialty, .brief, .portrait div, .screen, aside, article, .conversation, .tag, footer, footer>div, .shot')) {
        if((!el.matches("h1") && el.scrollHeight > el.clientHeight+2) || el.scrollWidth > el.clientWidth+2)
            bad.push(el.className || el.tagName);
    }
    for (const el of document.querySelectorAll('.source-guide')) {
        if(el.getBoundingClientRect().right > el.parentElement.getBoundingClientRect().right-6)
            bad.push('查看原话提示过长，请使用博主短名');
    }
    for(const el of document.querySelectorAll('.shot img')){
        if(el.width < el.parentElement.clientWidth * 0.65) bad.push('截图过长，请按内容截取');
    }
    for (const el of document.querySelectorAll('.pin,.ring')) {
        if(el.offsetTop < 0 || el.offsetTop + el.offsetHeight > el.parentElement.clientHeight+1 || el.offsetLeft < 0 || el.offsetLeft + el.offsetWidth > el.parentElement.clientWidth)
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


def launch_browser(pw):
    options = {}
    chrome = os.environ.get("POSTER_BROWSER") or shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        chrome = next((str(Path(os.environ[k]) / "Google/Chrome/Application/chrome.exe")
                       for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
                       if k in os.environ and (Path(os.environ[k]) / "Google/Chrome/Application/chrome.exe").exists()), None)
    if chrome:
        options["executable_path"] = chrome
    return pw.chromium.launch(**options)


def render(d, card, out, final, ident):
    from playwright.sync_api import sync_playwright
    from tempfile import TemporaryDirectory
    stamp = "虚构示例 · 不可发布" if d["demo"] else ""
    if not final:
        stamp = ("虚构示例 · " if d["demo"] else "") + "待确认 " + ident
    if d.get("source_example"):
        stamp += " · 引用待核实"
    target = out / (("release-" if final else "preview-") + ident)
    out.mkdir(parents=True, exist_ok=True)
    require(not target.exists(), f"该版已生成：{target}，可直接复用或指定新 --out")
    with TemporaryDirectory(dir=out) as temp, sync_playwright() as pw:
        work = Path(temp)
        browser = launch_browser(pw)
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
    d.pop("details", None)
    d.pop("channels", None)
    d.pop("lookup", None)
    d["media"].pop("side", None)
    if a.command == "choices":
        print("擅长方向", " · ".join(specialties(d)) or "待从当前智能体提炼，无依据则隐藏")
        items = menu(d)
        print("推荐顺序", " → ".join(items[k][0] for k in recommend(d)))
        for n, (k, (title, desc, *needs)) in enumerate(items.items(), 1):
            hint = f" [待核实 {needs[0]}]" if needs and not eligible(d, needs[0]) else ""
            print(f"{n:02}. {title}　{desc}{hint}　({k})")
        return
    validate(d, final=a.command == "export")
    media = {k: read_image(path.parent, v, d if k in ("intro_image", "avatar") else None) for k, v in d["media"].items() if v}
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
