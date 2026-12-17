# 本地执行指南

在技能目录外为每个博主单建工作目录。下文命令从技能目录执行，路径替换为当前任务的实际路径。脚本需要 Python 3.10+ 和简体中文字体，建议使用虚拟环境。首次运行按需安装依赖。

```sh
python -m pip install -r scripts/requirements.txt
python -m playwright install chromium
```

本机已有 Chrome 时可以省去第二步。也可用环境变量 POSTER_BROWSER 指定已安装的浏览器可执行文件。排版全程离线。独立取图工具只在使用时访问指定的公开页面。

## 1. 建稿

```sh
python scripts/poster.py init ../work/brief.json --category emotion
python scripts/poster.py choices ../work/brief.json
```

分类为 emotion、exam、consult 或 general。演练时使用 `init ../practice/brief.json --demo`，会生成虚构内容和示例域名，导出也带“不可发布”标记。正式项目另建稿件。用 UTF-8 编辑 JSON，不覆盖已有输入文件。只给智能体名称时，也可跳到第 2 节末尾，用 `creator.py` 一次完成检索和取图并生成 `brief.json`。

| 字段 | 如何填写 |
| --- | --- |
| name / agent / url | 博主对外短名、智能体全名、该智能体已核实的公开 HTTPS 直达链接。链接会成为二维码，不要含临时签名、凭据或后台地址 |
| intro / prompts | 当前智能体的开场白或简介、最多四个真实快捷问题。使用截图时保留原始界面 |
| agent_tags | 从当前智能体取得的真实标签数组，按代表性降序填写。去重后展示前四项。不要从其他稿件复制 |
| topics | 手工提炼或博主确认的方向，填写 1～4 条可覆盖默认排序。留空时先用 agent_tags，再尝试提取 intro 里明确列出的擅长方向。无依据则隐藏整行 |
| question / answer | 同一条公开或获准问答，均必填。可在不改变事实的前提下精简，文字排版使用当前智能体真实头像 |
| bio | 最多三行，建议每行 8～12 个字。照片版首行已包含博主短名时直接用作署名 |
| media | 见下表。未提供的字段留空，禁止替用户补假资料 |
| headline / subtitle | 两行标题数组，每行建议不超过七个汉字。留空使用默认标题。副标题建议不超过 22 个汉字 |
| capabilities | 只列有证据的能力。knowledge 专属知识库，followup 追问，context 当前上下文，memory 跨会话记忆，citations 可点开查证，voice 已核实的授权语音，trial 已核实的试用条件 |
| trial | 核实后的底部体验短句。留空则显示普通扫码入口和智能体名称。不能因别的博主免费几次就照抄 |
| selected / custom | 右栏按 selected 顺序排列。custom 可改候选或新增短句，每项为标题、说明两个字符串。新加的文字也要人工核实 |
| qa_topic | 问答主题，建议 2～6 个字，最多 12 字 |
| qa_edited | AI 精简或润色后设为 true，分隔栏标“AI 整理”。此时留空 media.qa_image |
| answer_focus | 可选。填一段回答中逐字存在的短语，在文字节选中用淡黄线强调 |
| source_example | 仅在要求预览尚待核实的“答案可查证”时使用 true，样稿无法正式导出。核实后填写真实能力并移除此字段，或改选有依据的宣传语 |
| style | 当前仅支持 warm |
| annotations | 可选，最多三处。每个标记给出 target、x、y、kind、text，位置相对目标截图左上角，横纵坐标各为 0 到 1 的比例。右侧没空间时自动放到左侧。看图检查不能挡住正文 |

素材为当前稿件所在目录内的相对路径，仅接受本地 PNG、JPEG 或 WebP。可用 pics 子目录。请先清除无关照片元数据和敏感信息。

| media 键 | 用途 |
| --- | --- |
| portrait | 一张授权写真。未提供时走简版 |
| logo / avatar | 平台透明标志与真实头像。文字节选必须提供与上半区一致的头像 |
| intro_image / qa_image | 上半区真实界面必填，建议宽 1000 像素以上。下半区原问答截图选填，需包含同一智能体头像和正确的引用引导。使用时原图优先，清空后按文字排版 |

## 2. 按当前页面实际内容取图

先填好 agent、url 和当前的 question。执行以下命令。已有当前智能体的授权截图和头像时可以直接检查并使用。

```sh
python scripts/capture.py ../work/brief.json
```

1. 取图工具使用无登录状态的手机视口，核对智能体全名、落地站点及链接中的智能体编号。元知图公开页若能识别展开控件，会展开快捷问题列表。若展开时页面折叠简介，则按实际边界拼接同一页面的原简介和问题列表。全程不点击提问、不提交消息。
2. 首条问候气泡和头像必须完整可见。`--end-text` 只限制快捷问题列表，后面的引导语仍要保留。首次结果会给出界面图片文件名、可识别的头像文件名及可能的圈注位置。打开检查后写到 `media.intro_image`、`media.avatar` 及 `annotations`。自动文件名绑定了智能体名称、URL 和图片内容，保持原名。外部提供的图片需人工核对身份。
3. 如果末行不合适，可重跑并追加 `--end-text "页面上可见的末行片段"`。可用 `--width 390` 调整换行（范围 360～480），或用 `--collapsed` 保留初次打开时的问题状态。不要复用上次截图的标记坐标。如果列表文字过长、页面有弹窗、无法读取或需要登录，改用已获准的真实界面截图。核对名称、头像、标签、按钮与问题完整性，禁止猜测或补画上半区。
4. 下半区默认使用同一智能体的问答文字，附真实头像、紫色提问气泡、白色回答框、链条符号、指向链条的箭头、“点击查看某某原话”和操作图标。分隔栏说明“引用图标示意”。使用完整问答截图时，检查图中已保留对应提示，避免重复叠加。缺少头像或引导的原图改用文字节选和当前头像。保留原回答作为核对依据。
5. 来源标记只描述真实界面的操作，静态海报无法点击。逐条核实引用对应关系。未经核实不得将 AI 整理稿当作博主逐字原话，也不得在正式图中选用“答案可查证”。

### 只给智能体名称时

```sh
python scripts/creator.py ../work/brief-dir --agent "智能体全名"
```

工具在公开页按名称检索，唯一精确匹配会写入 `../work/brief-dir/brief.json`，并保存真实界面和头像。出现同名或近似结果时，终端会列出候选名称、简介和 `key`；核对后带上 `--match KEY` 重跑。自动保留真实开场白和当前试用提示，代表问答、特殊能力、`qa_topic`、博主短名等仍需按本文和[选材与文案](editorial.md)核实填写。不要凭名称或标签猜能力；页面需要登录、名称不一致或找不到完整问题列表时，停止自动取图。

## 3. 编辑与排序

填好当前智能体资料和能力后重跑 choices。核对第一行擅长方向和候选顺序。没有明示标签时，按[选材与文案](editorial.md)读取简介和代表内容，提炼后写入 topics。init 只给出初始推荐，不会覆盖已经选择的顺序。候选严格按 `values.json` 的 11 个分组选择。元知图名称检索默认启用知识库、同会话接续和追问。`trial` 且 `free_count` 为 5 才可选 5 次体验，语音、可核验引用和长期记忆也按实际能力筛选。向博主列出可选宣传语，编号映射到实际键。以下是局部示例，需合并进完整稿件。假设已核实知识库、追问和当前上下文。

```json
{
  "agent_tags": ["亲密关系", "家庭沟通", "情绪困扰"],
  "topics": [],
  "capabilities": ["knowledge", "followup", "context"],
  "selected": ["feel", "specific", "ask", "context", "find"],
  "custom": {
    "specific": ["结合你的经历分析", "说说哪句话让你委屈，一起理清你在意的事。"],
    "find": ["不用逐条翻视频", "直接问你想找的那个问题。"]
  },
  "qa_topic": "家庭沟通",
  "qa_edited": true
}
```

右栏只排图标和标题。候选说明仅用于审稿，旧稿的 `details` 已停用。提问标注用 `quick`，优先检查取图工具建议的实际坐标。可加 `width` 和 `height`，分别表示圈选框占图宽、图高的比例，此时 x、y 是右边缘中点。`detail` 指普通提示，`source` 仅用于问答原图中已验证的引用位置，需同时核实 `citations`。

### 本机选稿表单

先运行 `python scripts/poster.py choices <brief.json>`，把 4～6 个选项键按最终推荐顺序同时写入 `ai_recommended` 和 `selected`，再启动：

```sh
python scripts/form.py ../work/creator-a --brief ../work/creator-a/brief.json --open
```

页面按三步让博主确认智能体名称、上传照片和简介、选排宣传语。只能选择当前能力已核实的 4～6 条，可改写、增删和排序。点击“确认宣传语，编辑海报”后进入可编辑海报初稿。在表单中改字会自动更新预览。只有点击“确认并保存高清海报”才生成最终的单张 PNG 和 `approved-<编号>.json`。照片只存在任务目录，不传给模型；更换智能体名称会清空旧照片和简介。没有准备 `ai_recommended` 时，界面会按规则初选，不会显示“AI 推荐”。

## 4. 预览和导出

```sh
python scripts/poster.py preview ../work/brief.json
python scripts/poster.py export ../work/brief.json --confirm VERSION
```

第一条命令会显示 output/preview- 后面带 12 位编号的路径。检查 `poster.png`（1080 × 1920）后向博主展示。**等博主确认该稿**再用实际编号替换 VERSION。两步使用相同的 --out 目录。用表单保存的新稿 `brief-<编号>.json` 可直接放在这两个命令里，不需要重新合并字段。不得把自动渲染通过视作博主确认。已存在同版本时复用，想保留多套独立结果可指定新的 --out 再走两步。

正式目录 `output/release-VERSION/` 只生成一张 `poster.png`（2160 × 3840）。校对稿留在 `output/preview-VERSION/`，不要随正式稿一起交付。修改时回到原始资料和 brief.json，重新预览。素材、文案、擅长方向或顺序变化后，旧编号不再有效。
