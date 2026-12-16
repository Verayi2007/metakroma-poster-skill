# 本地执行指南

在技能目录外为每个博主单建工作目录。下文命令从技能目录执行，路径替换为当前任务的实际路径。脚本需要 Python 3.10+ 和简体中文字体，建议使用虚拟环境。首次运行按需安装依赖。

```sh
python -m pip install -r scripts/requirements.txt
python -m playwright install chromium
```

本机已有 Chrome 时可以省去第二步。也可用环境变量 POSTER_BROWSER 指定已安装的浏览器可执行文件。渲染器不访问在线页面，先独立取得资料。

## 1. 建稿

```sh
python scripts/poster.py init ../work/brief.json --category emotion
python scripts/poster.py choices ../work/brief.json
```

分类为 emotion、exam、consult 或 general。演练时使用 `init ../practice/brief.json --demo`，会生成虚构内容和示例域名，导出也带“不可发布”标记。正式项目另建稿件。用 UTF-8 编辑 JSON，不覆盖已有输入文件。

| 字段 | 如何填写 |
| --- | --- |
| name / agent / url | 博主对外短名、智能体全名、该智能体已核实的公开 HTTPS 直达链接。链接会成为二维码，不要含临时签名、凭据或后台地址 |
| intro / topics / prompts | 精简开场白、最多五个话题、最多四个真实快捷问题。使用简介图时，文字字段仍用于连图 |
| question / answer | 同一条公开或获准问答。封面直接用 question。没有截图时以明确的对话示意呈现 |
| bio | 最多三行，建议每行 8～12 个字。仅简介也可单独排版 |
| media | 见下表。未提供的字段留空，禁止替用户补假资料 |
| headline / subtitle | 两行标题数组，每行建议不超过七个汉字。留空使用默认标题。副标题建议不超过 22 个汉字 |
| capabilities | 只列有证据的能力。knowledge 专属知识库，followup 追问，context 当前上下文，memory 跨会话记忆，citations 可点开查证，voice 已核实的授权语音，trial 已核实的试用条件 |
| trial / lookup | 核实后的底部体验短句与站内查找指引。留空则显示普通扫码入口和智能体名称。不能因别的博主免费几次就照抄 |
| selected / custom | 右栏按 selected 顺序排列。custom 可改候选或新增短句，每项为标题、说明两个字符串。新加的文字也要人工核实 |
| details | 默认 false。只在希望解释标题时开启，说明建议不超过两行。六条较长时优先关掉说明 |
| channels / style | wechat、xhs 的非空数组，按需交付。当前风格仅 warm |
| annotations | 可选，最多三处。每个标记给出 target、x、y、kind、text，位置相对目标截图左上角，横纵坐标各为 0 到 1 的比例。右侧没空间时自动放到左侧。看图检查不能挡住正文 |

素材为当前稿件所在目录内的相对路径，仅接受本地 PNG、JPEG 或 WebP。可用 pics 子目录。请先清除无关照片元数据和敏感信息，导出的 HTML 内嵌所用原图。

| media 键 | 用途 |
| --- | --- |
| portrait / side | 授权人物主图、可选第二张封面图。没有主图走简版，避免用侧面照暗中代替主图 |
| logo / avatar | 平台透明标志和智能体头像，缺省用文字及首字 |
| intro_image / qa_image | 简介加快捷问题的截图、问答截图。各自接近方形或横图，建议 1000 像素宽。不要塞进整张长截图 |

## 2. 编辑与排序

填好能力后重跑 choices。init 只给出初始推荐，不会覆盖已经选择的顺序。向博主列出可选宣传语，编号映射到实际键。以下是局部示例，需合并进完整稿件。假设已核实知识库、追问和当前上下文。

```json
{
  "capabilities": ["knowledge", "followup", "context"],
  "selected": ["feel", "specific", "ask", "context", "find"],
  "custom": {
    "specific": ["结合你的经历分析", "说说哪句话让你委屈，一起理清你在意的事。"],
    "find": ["不用逐条翻视频", "直接问你想找的那个问题。"]
  },
  "details": false
}
```

标注示例为 `{"target":"intro_image","x":0.42,"y":0.61,"kind":"quick","text":"点一下就能问"}`。kind 还可为 detail 或 source。source 仅用于 qa_image 上已经点开核对的真实引用位置，不会自动生成引用图标。

## 3. 预览和导出

```sh
python scripts/poster.py preview ../work/brief.json
python scripts/poster.py export ../work/brief.json --confirm VERSION
```

第一条命令会显示 output/preview- 后面带 12 位编号的路径。逐张检查后向博主展示。**等博主确认该稿**再用实际编号替换 VERSION。两步使用相同的 --out 目录。不得把自动渲染通过视作博主确认。已存在同版本时复用，想保留多套独立结果可指定新的 --out 再走两步。

导出目录含所选渠道的 PNG，微信为 1080×1920 和 2160×3840，小红书为三张 1080×1440。source.html 为离线排版文件，posters.zip 包含交付文件。修改优先回到 brief.json 和素材，避免直接改导出文件导致两个渠道不一致。平台自动读取、照片收集页面、账号和分发均不在本技能内。
