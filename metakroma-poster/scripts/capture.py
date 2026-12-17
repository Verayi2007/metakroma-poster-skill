"""Capture a public mobile agent view. No login, form input or messages. Only the known question-list toggle is expanded."""
import argparse
import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageStat
from playwright.sync_api import Error, sync_playwright

from poster import launch_browser, require, shot_digest, uri

# Locate complete lines of rendered content, not a particular site's class names.
MEASURE = r"""({name, end, prompts, question, extra}) => {
    const norm = s => s.replace(/\s+/g, '').trim();
    const rows = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while(walker.nextNode()){
        const n=walker.currentNode, el=n.parentElement, text=norm(n.textContent);
        if(!text || !el || el.closest('script,style,noscript,textarea,button[hidden]')) continue;
        const r=document.createRange(); r.selectNodeContents(n);
        const rect=r.getBoundingClientRect(), css=getComputedStyle(el);
        if(rect.width<2 || rect.height<5 || rect.right<=0 || rect.left>=innerWidth ||
           rect.top<0 || rect.top>=innerHeight || css.visibility==='hidden' || css.opacity==='0') continue;
        const center=document.elementFromPoint(rect.left+rect.width/2,rect.top+rect.height/2);
        if(!center || (!center.contains(el) && !el.contains(center))) continue;
        let box=rect;
        for(let p=el;p && p!==document.body;p=p.parentElement){
            const b=p.getBoundingClientRect();
            if(b.height>rect.height+34 || b.width>innerWidth*.99 || b.width>rect.width+48) break;
            if(b.width>=rect.width && b.height>=rect.height) box=b;
        }
        rows.push({text,top:rect.top,bottom:rect.bottom,b:box.bottom,x:box.right,
                   y:box.top,w:box.width,h:box.height});
    }
    rows.sort((a,b)=>a.top-b.top);
    const title=rows.find(r=>r.text===norm(name) || r.text==='@'+norm(name));
    if(!title) return {error:'未识别到当前智能体全名，请核对页面、名称或登录状态'};
    const cap=innerWidth*1.11-extra;
    if(title.top>cap*.68) return {error:'智能体名称位置异常，请检查页面遮挡或改用人工取图'};
    const after=rows.filter(r=>r.top>title.bottom-1);
    const stop=after.find(r=>/^(未订阅|订阅解锁|登录后|去登录|请输入|输入你的|发送$|风险提示|对话记录|历史对话)/.test(r.text));
    const limit=Math.min(cap,stop?stop.top-13:innerHeight);
    const eligible=after.filter(r=>r.bottom<limit && r.b+3<=limit && r.text.length>=3 && !r.text.startsWith('@'));
    const match=end?eligible.find(r=>r.text.includes(norm(end))):eligible.at(-1);
    if(!match) return {error:'未找到完整的简介或快捷问题。请核对末行文字，或改用已授权的清晰截图'};
    const next=rows.find(r=>r.top>=match.bottom+1);
    let bottom=Math.min(limit, Math.max(match.bottom+12,match.b+5));
    if(next) bottom=Math.min(bottom, (match.bottom + next.top)/2 + 1);
    if(bottom<match.bottom || rows.some(r=>r.top<bottom && r.bottom>bottom))
        return {error:'候选边界会截断文字，请指定更靠前的完整末行'};
    const cut=Math.floor(bottom);
    const grid=document.querySelector('.quick-grid-scroll');
    const visibleBottom=grid ? Math.min(limit,grid.getBoundingClientRect().bottom) : limit;
    const quick=Array.from(document.querySelectorAll('.quick-grid-scroll .quick'))
      .map(el=>({text:norm(el.innerText),box:el.getBoundingClientRect()}))
      .filter(({box:b})=>b.width>0 && b.height>0 && b.top>=0 && b.bottom<=visibleBottom+1 &&
          b.left>=0 && b.right<=innerWidth+1 && (!end || b.top<match.bottom));
    // Use complete pill boundaries, including short questions and adjacent buttons.
    const last=quick.length ? Math.ceil(Math.max(...quick.map(q=>q.box.bottom))) : 0;
    const result={width:innerWidth,height:last ? last+4 : cut,
                  hasNotice:after.some(r=>r.text.startsWith("风险提示"))};
    const selected=quick.find(q=>q.text===norm(question))
        || quick.find(q=>prompts.map(norm).includes(q.text)) || quick[0];
    if(selected){
        const b=selected.box;
        result.mark={target:'intro_image',kind:'quick',text:'点此提问',
            x:b.right/innerWidth,y:(b.top+b.height/2)/result.height,
            width:b.width/innerWidth,height:b.height/result.height};
    }
    return result;
}"""


def wait_for_profile(page):
    # The mobile app first paints a black placeholder, then fills in the avatar.
    avatar = page.locator(".agent-card-avatar img")
    if avatar.count():
        page.wait_for_function("""() => {
            const a = document.querySelector(".agent-card-avatar img");
            return a && a.complete && a.naturalWidth > 1;
        }""", timeout=12000)
    page.evaluate("""async () => {
        const visible = Array.from(document.images).filter(i=>i.getBoundingClientRect().top<innerWidth*1.2);
        await Promise.race([Promise.allSettled(visible.map(i=>i.decode())),new Promise(r=>setTimeout(r,5000))]);
    }""")
    page.wait_for_timeout(400)


def read_avatar(page, photo):
    # An image can finish decoding before the app replaces its placeholder.
    for _ in range(12):
        data = photo.screenshot(scale="device", timeout=4000)
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
            center = im.crop((w//5, h//5, w*4//5, h*4//5))
            if max(ImageStat.Stat(center).stddev[:3]) > 3:
                return data
        page.wait_for_timeout(600)
    raise ValueError("头像仍为单色占位图，请稍后重试或改用核实过的头像和截图")


def expand_questions(page):
    if urlsplit(page.url).hostname != "h5.metakroma.com":
        return None
    toggle = page.locator(".quick-toggle")
    grid = page.locator(".quick-grid-scroll")
    if (toggle.count() != 1 or not toggle.is_visible() or grid.count() != 1 or
            not page.locator(".quick-grid-collapsed").count()):
        return None
    # Collect the complete profile before the app collapses it to make space.
    top = round(grid.bounding_box()["y"])
    if top < 60 or top > page.viewport_size["width"]*.85:
        return None
    header = page.screenshot(clip=dict(x=0, y=0, width=page.viewport_size["width"], height=top))
    toggle.click(timeout=3000)
    page.wait_for_timeout(650)
    wait_for_profile(page)
    start = round(grid.bounding_box()["y"])
    return (header, top, start) if 0 < start < top-5 else None


def combine(page, first, second, width, height):
    # Reassemble only the two unmodified crops from this one page at native scale.
    sheet = page.context.new_page()
    try:
        sheet.set_viewport_size({"width": width, "height": height})
        sheet.set_content('<meta name="viewport" content="width=device-width,initial-scale=1">'
                          '<style>body{margin:0}img{width:100%;display:block}</style>'
                          + "".join(f'<img src="{uri(data)}">' for data in (first, second)))
        sheet.evaluate("async () => await Promise.all(Array.from(document.images, x=>x.decode()))")
        return sheet.screenshot(scale="device")
    finally:
        sheet.close()


def first_greeting(page):
    # Locate the actual first assistant bubble, never a replacement string.
    bubble = page.locator(".agent-message .bubble:visible, .messages .bubble:visible, .bubble:visible").first
    if not bubble.count():
        return None
    return bubble.evaluate("""el => {
        const row = el.closest('.agent-message') || el;
        const r = row.getBoundingClientRect();
        if (!el.innerText.trim() || r.top < 0 || r.height < 12) return null;
        return {text:el.innerText.trim(), y:Math.floor(r.top), bottom:Math.ceil(r.bottom)};
    }""")


def capture(page, d, end="", expand=True):
    wait_for_profile(page)
    pieces = expand_questions(page) if expand else None
    extra = pieces[1]-pieces[2] if pieces else 0
    page.evaluate("async () => {await document.fonts.ready; await Promise.all([...document.images]"
                  ".filter(x => x.complete && x.naturalWidth).map(x => x.decode().catch(()=>{})))}")
    greeting = first_greeting(page)
    if urlsplit(page.url).hostname == "h5.metakroma.com":
        require(greeting, "未找到智能体第一句开场白，请重新取图")
    if greeting:
        d["greeting"] = greeting["text"]
        require(greeting["bottom"] <= page.viewport_size["height"] - 100,
                "开场白超出显示区，请提高视口或收起快捷问题后重试")
    opts = dict(name=d["agent"], end=end, extra=extra, prompts=d.get("prompts", []), question=d.get("question", ""))
    layout = page.evaluate(MEASURE, opts)
    require("error" not in layout, layout.get("error"))
    start = pieces[2] if pieces else 0
    width, height = layout["width"], layout["height"]
    prompt_cut = height
    # In a poster the published quick questions and greeting are separate excerpts.
    # Never include an intervening warning panel in the pixels of the saved asset.
    split = greeting and (end or layout["hasNotice"]) and height < greeting["y"]
    if greeting and not split:
        height = max(height, greeting["bottom"] + 7)
    require(height > start, "未找到有效的问题列表，请用 --collapsed 重试")
    clip = dict(x=0, y=start, width=width, height=height-start)
    pixels = page.screenshot(clip=clip, scale="device")
    mark = layout.get("mark")
    if split:
        y = max(height, greeting["y"] - 6)
        tail = greeting["bottom"] + 7 - y
        extra_pixels = page.screenshot(clip=dict(x=0, y=y, width=width, height=tail), scale="device")
        pixels = combine(page, pixels, extra_pixels, width, height-start+tail)
        height += tail
    if pieces:
        pixels = combine(page, pieces[0], pixels, width, height+extra)
    if mark:
        mark["y"] = (mark["y"]*prompt_cut + extra) / (height+extra)
        mark["height"] *= prompt_cut / (height+extra)
    return pixels, mark


def check_destination(url, landed):
    start, current = urlsplit(url), urlsplit(landed)
    require(current.scheme == "https" and current.hostname == start.hostname,
            "页面跳到了其他站点，请核对公开的智能体直达链接")
    for key in ("agentId", "agent_id"):
        expected = parse_qs(start.query).get(key)
        require(not expected or expected == parse_qs(current.query).get(key),
                "跳转后智能体编号不符，已停止取图")


def snapshot(page, d, end_text="", expand=True):
    name = re.compile(r"^\s*@?" + re.escape(d["agent"].strip()) + r"\s*$")
    page.get_by_text(name).first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(1100)
    check_destination(d["url"], page.url)
    wait_for_profile(page)
    photo = page.locator(".agent-card-avatar")
    avatar = None
    if photo.count() == 1 and photo.is_visible():
        avatar = read_avatar(page, photo)
    data, mark = capture(page, d, end_text, expand)
    check_destination(d["url"], page.url)
    return data, avatar, mark


def save_capture(folder, d, data, avatar):
    files = {}
    for key, prefix, pixels in (("intro_image", "intro", data), ("avatar", "avatar", avatar)):
        if not pixels:
            continue
        file = folder / f"{prefix}-{shot_digest(d, pixels)}.png"
        if not file.exists():
            file.write_bytes(pixels)
        require(file.read_bytes() == pixels, "同名素材已更改，请在独立目录取图")
        files[key] = file.name
    return files


def main():
    parser = argparse.ArgumentParser(description="按当前智能体名称与可见内容截取手机界面")
    parser.add_argument("brief", type=Path)
    parser.add_argument("--end-text", default="", help="指定截图要保留的末行原文片段")
    parser.add_argument("--collapsed", action="store_true", help="保留首次打开页面时的问题列表状态")
    parser.add_argument("--width", type=int, default=401, choices=range(360, 481), metavar="360-480")
    args = parser.parse_args()
    path = args.brief.resolve()
    d = json.loads(path.read_text(encoding="utf-8-sig"))
    require(not d["demo"] and d["agent"].strip(), "请使用已填写智能体全名的正式稿")
    url = urlsplit(d["url"])
    require(url.scheme == "https" and url.hostname and not url.username and not url.password,
            "请提供经核实的公开 HTTPS 智能体页面")
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            context = browser.new_context(viewport={"width": args.width, "height": 1180}, locale="zh-CN",
                                    device_scale_factor=3, is_mobile=True, has_touch=True,
                                    accept_downloads=False)
            page = context.new_page()
            page.goto(d["url"], wait_until="domcontentloaded", timeout=30000)
            data, avatar, mark = snapshot(page, d, args.end_text, not args.collapsed)
        finally:
            browser.close()
    files = save_capture(path.parent, d, data, avatar)
    print("请看图核对名称、头像、显示范围与隐私，确认后填写 media.intro_image", files["intro_image"])
    if avatar:
        print("问答头像，确认后填写 media.avatar", files["avatar"])
    if mark:
        print("点此提问标注，请连同新截图一起写入 annotations", json.dumps(mark, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Error as exc:
        stage = str(exc).split(":", 1)[0]
        hint = stage if re.fullmatch(r"[A-Za-z_.]+", stage) else "浏览器"
        sys.exit(f"{hint} 取图失败。请检查网络、浏览器和名称，或使用授权的实际截图。")
    except (ValueError, TypeError, KeyError, OSError) as exc:
        sys.exit(f"取图失败：{exc}")
