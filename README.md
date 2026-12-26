# Codex Work Archive

**找回 Codex 和 Work 旧对话里的一句话，把决定带到下一个窗口。**

将这台电脑上的用户会话整理成可搜索的 Markdown。旧对话接着聊，再采集时只更新有变化的文件。普通文件夹就能用，无需 Obsidian、API 密钥、云端账号授权或额外的 AI 模型。

**[下载 v0.1.1 完整包](https://github.com/ICstudy/codex-work-archive/releases/download/v0.1.1/Codex-Work-Archive-v0.1.1.zip)** · [使用说明与 AI 代装](INSTALL.md) · [校验文件](https://github.com/ICstudy/codex-work-archive/releases/download/v0.1.1/SHA256SUMS.txt) · [English](README.en.md)

## 先用虚构对话试一分钟

1. 解压完整包，双击 **`Start.html`**，选「试读虚构示例」。这一步只用浏览器。
2. 搜索「报名」。找到“上次有人以为得先报名”，再看最后一条反馈。换书会这次无需报名，有名额限制时要重新确认。
3. 点「整理项目交接」。只写你想让下次沿用的要求和例外。确认后下载一篇 Markdown，原对话留在本机。

![在离线阅读页中查找虚构换书会的报名要求](docs/reader.png)

## 采集自己的聊天

需要 **Python 3.9 或更新版本**。有 Zstandard 压缩日志时推荐带 `compression.zstd` 的 Python 3.14+。解压后在程序目录运行，建议先试一篇。

| 平台 | 交互入口 | 终端命令 |
| --- | --- | --- |
| Windows | 双击 `Run.cmd` | `py -3 -B archive.py menu` |
| macOS | 双击 `Run.command`，打不开时使用终端 | `python3 -B archive.py menu` |
| Linux | 在终端运行 | `python3 -B archive.py menu` |

**先预览，再保存。** 选一个私人目录，默认是当前用户主目录下的 `AI-Local`。可选择是否在屏幕上显示对话首句。输入短编号保存所选会话，直接回车退出。只有想采集全部可用主会话时才输入 `ALL`。

打开 `Chat-Archive/Codex-Work/Index.md`，可从索引点进每篇对话。想搜索时，打开程序包里的 `Start.html`，在 `Chats` 中多选要看的文件。普通文本编辑器也能读。

> **归档是私人明文。** 遮蔽规则可能漏掉人名、地址、凭据和其他敏感内容。请选自己控制、不会公开同步的目录。不要把聊天、数据库、索引或截图上传到 GitHub。仅处理你有权保存的记录。[隐私与安全](SECURITY.md)

## 已用过 v0.1.0？

旧版可能在数据库进度完整时漏掉中间的消息，也可能拒绝压缩后的续聊。新版保留原 Markdown 格式。请停止旧版前台采集，在新程序目录用原来的来源、私人目录和排除范围核对。先试一个短编号。

```sh
python3 -B archive.py audit --only 0123456789abcdef
```

`audit` 只读。确认范围后，`repair` 可备份旧稿并补入缺失的消息。含禁存要求的会话会被跳过，已有副本不会自动删除。详见[升级步骤](INSTALL.md#升级和停用)和[核对结果说明](docs/Guide.md#核对历史和补漏)。

## 与 Maintain AI Preferences 配合

[Maintain AI Preferences v0.2.0](https://github.com/ICstudy/maintain-ai-preferences/tree/v0.2.0) 用 `AI-Memory` 保存可以交给 AI 的摘要。两套工具可以共用一个私人目录，原文和小结分开放。

```text
AI-Local/
├── Chat-Archive/Codex-Work/       私人聊天，采集时建立
│   ├── Index.md
│   └── Chats/
└── AI-Memory/                    可选，新建或沿用现有记忆库
    ├── Start.md
    ├── Projects/                 核对过的项目交接
    ├── Preferences/
    ├── Context/
    ├── Cases/
    └── Methods/
```

- **已有记忆库**　把私人目录选为 `AI-Memory` 的上一级。采集时不写记忆库，不需要重新初始化。
- **还没有库**　可用 `python3 -B archive.py init` 建立配套空白库。已有同名目录会停止。也可以只用聊天归档。
- **让下个窗口接着做**　在本工具的阅读页填写、核对并下载项目交接。把文件移入自己的 `AI-Memory/Projects/`。可在配套工作台的「打开旧记录」里继续编辑，或在「准备交接」里检查日期和内容。请只给 AI 这一篇需要的文件。

本工具不调用模型、不自动推断长期偏好，也不把聊天整篇复制到记忆库。历史指令只供核对。[两套工具如何衔接](docs/Format.md)

## 常用命令

在解压目录运行。Windows 上将 `python3` 换成 `py -3`。如果用了自选目录，请在写入或核验命令中加上 `--root` 并指定同一位置。

```sh
# 只读扫描，输出短编号、日期和条数
python3 -B archive.py scan

# 只采集所选会话。把示例编号换成扫描结果
python3 -B archive.py save --only 0123456789abcdef

# 核对现有索引与正文，不再读取聊天来源
python3 -B archive.py verify
```

想持续更新，可用 `watch --only 短编号` 或 `watch --all`。默认每 5 分钟检查一次，窗口关闭或按 Ctrl+C 就结束。程序不会安装后台服务或配置开机启动。[全量、排除与异常处理](docs/Guide.md)

## 覆盖范围

读取当前用户配置目录中的 `sessions`、`archived_sessions`，以及可识别的本地 SQLite 会话记录。保留用户消息、助手最终回复、可见方案和附件标记。跳过工具调用、推理、进度播报和子代理。识别到明确的禁存请求时跳过整组。结构冲突、分段无法核实或发现手工改动时保留旧记录。

仅覆盖本机可读的对应格式。云端独有聊天、浏览器记录、其他用户、远程环境和附件原件不在采集范围内。客户端更新可能改变格式，第一次使用请对照原对话抽查。[验证记录和局限](tests/README.md) · [更新记录](CHANGELOG.md) · [MIT 许可](LICENSE)

独立社区项目，与 OpenAI 或 Obsidian 官方无隶属关系。
