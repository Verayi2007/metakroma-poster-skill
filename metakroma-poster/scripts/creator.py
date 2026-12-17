"""Public name lookup and ordered selections for the creator form."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from playwright.sync_api import Error, sync_playwright

from capture import save_capture, snapshot
from poster import (LIB, available, check_order, launch_browser, new_brief, read_image,
                    recommend, require, specialties)

HOME = "https://h5.metakroma.com/"


def category_for(text):
    for key, words in [
        ("exam", "考研|保研|备考|复习|择校|考试|错题|阅读理解"),
        ("emotion", "亲密关系|情感|心理|原生家庭|情绪|恋爱|依恋|内耗|NPD|创伤"),
        ("consult", "咨询|职业|法律|财税|就业|求职|创业|合同|财务|风险"),
    ]:
        if re.search(words, text, re.I):
            return key
    return "general"


def pick_result(rows, query, chosen=None):
    exact = [r for r in rows if r["name"].strip() == query.strip()]
    if chosen:
        hits = [r for r in rows if r["key"] == chosen]
        require(len(hits) == 1, "候选已变化或无法区分，请重新搜索或使用已核实的直达链接")
        return hits[0]
    if len(exact) == 1:
        return exact[0]
    return None


def find_cards(page, query):
    page.goto(HOME, wait_until="domcontentloaded", timeout=25000)
    box = page.locator(".search input:visible").first
    box.fill(query, timeout=12000)
    box.press("Enter")
    page.wait_for_timeout(1400)
    cards = page.locator(".agent-card:visible")
    # Wait for the public search view to stop changing, including lazy-loaded cards.
    old = None
    for _ in range(10):
        results = cards.evaluate_all("""cards => cards.map((c,i) => ({
            index:i, name:c.querySelector('.agent-card-title')?.innerText.trim() || '',
            intro:c.querySelector('.agent-card-description-visible')?.innerText.trim() || '',
            tags:[...c.querySelectorAll('.agent-card-tag')].map(t=>t.innerText.trim()).filter(Boolean)
        }))""")
        if results and results == old:
            break
        old = results
        page.wait_for_timeout(450)
    else:
        require(not results, "搜索结果还在变化，请重试")
    for row in results:
        profile = [row["name"], row["intro"], row["tags"]]
        row["key"] = hashlib.sha256(json.dumps(profile).encode()).hexdigest()[:16]
    return results


def build_profile(row, url, prompts):
    parts = urlsplit(url)
    ids = parse_qs(parts.query).get("agentId", [])
    require(parts.scheme == "https" and parts.netloc == urlsplit(HOME).netloc
            and parts.path == "/pages/dialog/detail" and len(ids) == 1 and ids[0].isdigit(),
            "请检查当前智能体的公开体验入口")
    text = " ".join([row["name"], row["intro"], *row["tags"], *prompts])
    d = new_brief(category_for(text))
    d.update(agent=row["name"], name=row["name"], intro=row["intro"],
             agent_tags=list(dict.fromkeys(row["tags"])), prompts=prompts[:4],
             url=HOME + "pages/dialog/detail?agentId=" + ids[0],
             question=prompts[0] if prompts else "")
    # Product-wide capabilities supplied by MetaKroma. Per-agent entitlements are separate.
    d["capabilities"] = ["knowledge", "followup", "context"]
    d["selected"] = recommend(d)
    return d


def apply_public_terms(d, text):
    match = re.search(r"免费(?:体验|提问|试问|问)\s*([一二三四五六七八九十]|\d+)\s*次", text)
    if match:
        value = match[1]
        count = int(value) if value.isdigit() else "零一二三四五六七八九十".index(value)
        d["free_count"] = count
        if count > 0 and "trial" not in d["capabilities"]:
            d["capabilities"].append("trial")
    d["selected"] = recommend(d)



def publication_identity(context):
    """Use the host's current published record. Never follow a client-supplied URL."""
    require(isinstance(context, dict), "缺少发布资料")
    name, agent_id = context.get("name"), context.get("agentId")
    require(isinstance(name, str) and 0 < len(name.strip()) <= 100, "发布资料缺少智能体全名")
    require(isinstance(agent_id, (str, int)) and re.fullmatch(r"[1-9][0-9]{0,24}", str(agent_id)),
            "请在发布成功并取得有效智能体编号后生成海报")
    intro, tags = context.get("intro", ""), context.get("tags", [])
    require(isinstance(intro, str) and isinstance(tags, list) and all(isinstance(x, str) for x in tags),
            "请检查发布页简介和标签")
    return (dict(name=name.strip(), intro=intro, tags=tags),
            HOME + "pages/dialog/detail?agentId=" + str(agent_id))


def from_publication(context, folder):
    row, url = publication_identity(context)
    result = _open_profile(folder, publication=(row, url))
    d = result["draft"]
    require(d["media"].get("avatar") and d["media"].get("intro_image"),
            "当前智能体的头像或截图尚未就绪，请稍后重试")
    return d


def lookup(query, folder, chosen=None):
    require(isinstance(query, str) and 0 < len(query.strip()) <= 100, "请填写智能体名称")
    query = query.strip()
    return _open_profile(folder, query=query, chosen=chosen)


def _open_profile(folder, *, query=None, chosen=None, publication=None):
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        try:
            context = browser.new_context(viewport={"width":401,"height":1180}, locale="zh-CN",
                                          device_scale_factor=3, is_mobile=True, has_touch=True,
                                          accept_downloads=False)
            page = context.new_page()
            if publication:
                row, published_url = publication
                page.goto(published_url, wait_until="domcontentloaded", timeout=25000)
            else:
                rows = find_cards(page, query)
                require(rows, "未找到公开智能体，请核对名称及发布状态")
                row = pick_result(rows, query, chosen)
                if not row:
                    return {"matches": [{k:v for k,v in r.items() if k != "index"} for r in rows]}
                card = page.locator(".agent-card:visible").nth(row["index"])
                title = card.locator(".agent-card-title")
                require(title.inner_text().strip() == row["name"], "结果已变化，请重新搜索")
                title.click(timeout=6000)
                page.wait_for_url(re.compile(r"/pages/dialog/detail\?.*agentId="), timeout=12000)
            page.locator(".agent-card-avatar").first.wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(800)
            prompts = [t.strip() for t in page.locator(".quick-grid-scroll .quick").all_inner_texts()
                       if t.strip()]
            d = build_profile(row, published_url if publication else page.url, prompts)
            screen, avatar, mark = snapshot(page, d)
            apply_public_terms(d, page.locator("body").inner_text().split(d.get("greeting") or "\0")[-1][-180:])
        finally:
            browser.close()
    folder.mkdir(parents=True, exist_ok=True)
    d["media"].update(save_capture(folder, d, screen, avatar))
    if mark:
        d["annotations"].append(mark)
    return {"draft": d}


def apply_recommendations(d, ranked):
    """Use model-selected IDs only, after checking capability gates. Preserve manual sort."""
    approved = check_order(d, ranked)
    d["ai_recommended"] = approved
    if not d.get("manual_order"):
        d["selected"] = list(approved)


def rank_input(d):
    return {"agent": d["agent"], "intro": d["intro"], "topics":specialties(d),
            "prompts": d["prompts"], "question":d["question"],
            "options":[{"id":k, "title":v[0], "benefit":v[1],
                        "value":LIB["groups"].get(LIB["map"].get(k), "自定义")} for k,v in available(d).items()]}


def form_data(d, folder):
    pool = available(d)
    media = {k:read_image(folder, d["media"][k], d) for k in ("intro_image", "avatar", "portrait")
             if d["media"].get(k)}
    return dict(agent=d["agent"], intro=d["intro"], topics=specialties(d), media=media,
                options=[dict(id=k, title=v[0], reason=v[1], group=LIB["groups"].get(LIB["map"].get(k), "自定义")) for k,v in pool.items()],
                recommended=recommend(d), selected=d["selected"],
                source="ai" if d.get("ai_recommended") else "rules", bio="\n".join(d["bio"]))


def personalize(d, order, bio="", portrait=""):
    require(isinstance(bio, str), "简介应为文字")
    lines = [t.strip() for t in bio.splitlines() if t.strip()]
    require(len(lines) <= 3, "个人简介最多三行")
    return {**d, "selected":check_order(d, order), "manual_order":True, "bio":lines,
            "media":{**d["media"], "portrait":portrait}}


def write_draft(path, d):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(d, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description="按智能体名称生成本地海报选稿资料")
    parser.add_argument("folder", type=Path, help="独立工作目录")
    parser.add_argument("--agent", required=True, help="公开智能体名称")
    parser.add_argument("--match", help="从同名或近似结果中选定的 key")
    a = parser.parse_args()
    out = a.folder.resolve() / "brief.json"
    require(not out.exists(), "此目录已有稿件，请换用新目录，避免覆盖手选结果")
    result = lookup(a.agent, out.parent, a.match)
    if "matches" in result:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    d = result["draft"]
    write_draft(out, d)
    print(out)
    print(json.dumps({k:d[k] for k in ("agent","intro","agent_tags","prompts","category","selected")},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Error as exc:
        sys.exit("公开检索或截图失败，请检查网络和智能体名称。" + type(exc).__name__)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
