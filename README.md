# 元知图博主智能体海报

这是一个可单独安装的 Codex Skill。它根据已发布智能体的资料和真实问答，提炼当前博主的擅长方向，每次只交付一张高清竖版海报。博主在对话里挑选、修改和排序 4～6 条宣传语，确认预览后再导出。

## 使用

将 [metakroma-poster](metakroma-poster) 整个目录复制到本机 Codex 的 skills 目录，重新打开会话。可先在本仓库目录安装脚本依赖。需 Python 3.10+ 和中文字体。有 Chrome 时可省去第二行。

```sh
python -m pip install -r metakroma-poster/scripts/requirements.txt
python -m playwright install chromium
```

在 Codex 中输入类似请求。

> 用 $metakroma-poster 给这个已发布的情感类智能体做一张海报。请从智能体简介和内容提炼擅长方向。我有主页链接、授权写真和一条带出处的真实问答。先推荐五条大字，暂时不要解释小字，给我看初稿。

也可以用虚构资料在仓库根目录体验预览。

```sh
python metakroma-poster/scripts/poster.py init ../demo/brief.json --demo
python metakroma-poster/scripts/poster.py choices ../demo/brief.json
python metakroma-poster/scripts/poster.py preview ../demo/brief.json
```

预览输出到演示目录下的 output 文件夹。导出需使用对应版本的确认编号，演示图始终带标识。完整操作见 [工作流和字段](metakroma-poster/references/workflow.md)。

## 价值点库

| 适用范围 | 可选宣传语 |
| --- | --- |
| 通用（12 条） | 想问就问，不用等私信、不用翻遍往期内容、按你的情况分析、尽情追问没负担、刚聊过的事，接着问、上次聊到哪，接着聊、答案可查证、先体验，再决定、也能听语音回复、知道下一步怎么做、把选择摆在一起看、没想好怎么问也能聊 |
| 心理与情感（4 条） | 情绪有回应、看懂反复出现的困扰、帮你想好怎么开口、看懂相处中的误会 |
| 考研与学习（4 条） | 按剩余时间排复习计划、卡在哪一步，就讲哪步、搞清楚为什么做错、把择校条件列清楚 |
| 专业咨询（3 条） | 先弄清要准备什么、提前看到容易漏的事、把待核实的事列清楚 |

每位博主可从通用项和所属领域选 4～6 条，也可改写或自定义。追问、记忆、引用、语音、知识库和试用等都按当前智能体已核实的能力展示。详细说明见[价值点库](metakroma-poster/assets/values.json)。

## 范围

- 当前一套暖黄紫色风格。可单独提供照片、简介，也可都留空。
- 单张 `poster.png`，正式尺寸为 2160 × 3840。二维码由当前智能体的链接生成，出图后本地回读核对。
- “擅长方向”展示当前智能体有依据的话题。标签、简介、开场白、代表性问答由助手核对，最多展示四项，无法确定时隐藏。
- 资料采集、证据判断与文案由使用技能的助手完成。脚本负责离线排版、校验和导出。没有官网页面、登录系统、发布接口或飞书依赖。

## 测试

```sh
python -m unittest discover -s tests -v
```

用虚构内容检查四类推荐、顺序和自定义、版本变更、擅长方向切换、单图输出、输入约束、版面、导出尺寸和二维码。业务资料、照片和生成物应保存在仓库之外。
