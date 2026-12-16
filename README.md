# 元知图博主智能体海报

这是一个可单独安装的 Codex Skill。它根据已发布智能体的资料和真实问答，为博主生成微信分享海报和小红书三连图。博主在对话里挑选、修改和排序 4～6 条宣传语，确认预览后再导出。

## 使用

将 [metakroma-poster](metakroma-poster) 整个目录复制到本机 Codex 的 skills 目录，重新打开会话。可先在本仓库目录安装脚本依赖。需 Python 3.10+ 和中文字体。有 Chrome 时可省去第二行。

```sh
python -m pip install -r metakroma-poster/scripts/requirements.txt
python -m playwright install chromium
```

在 Codex 中输入类似请求。

> 用 $metakroma-poster 给这个已发布的情感类智能体做微信海报和小红书三连图。我有主页链接、两张授权照片和一条带出处的真实问答。先推荐五条大字，暂时不要解释小字，给我看初稿。

也可以用虚构资料在仓库根目录体验预览。

```sh
python metakroma-poster/scripts/poster.py init ../demo/brief.json --demo
python metakroma-poster/scripts/poster.py choices ../demo/brief.json
python metakroma-poster/scripts/poster.py preview ../demo/brief.json
```

预览输出到演示目录下的 output 文件夹。导出需使用对应版本的确认编号，演示图始终带标识。完整操作见 [工作流和字段](metakroma-poster/references/workflow.md)。

## 范围

- 当前一套暖黄紫色风格。可单独提供照片、简介，也可都留空。
- 主图和小红书第二张复用问答素材，二维码由同一个智能体链接生成，出图后本地回读核对。
- 覆盖心理情感、考研学习、专业咨询和通用方向。候选内容存放在 [价值点库](metakroma-poster/assets/values.json)。
- 资料采集、证据判断与文案由使用技能的助手完成。脚本负责离线排版、校验和打包。没有官网页面、登录系统、发布接口或飞书依赖。

## 测试

```sh
python -m unittest discover -s tests -v
```

用虚构内容检查四类推荐、顺序和自定义、版本变更、截图复用、输入约束、版面、导出尺寸和二维码。业务资料、照片和生成物应保存在仓库之外。
