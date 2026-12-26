# 解压后就能开始

[返回首页](README.md) · [使用指南](docs/Guide.md) · [隐私说明](SECURITY.md)

**先试读，不必先采集。** 解压 [v0.1.1 完整包](https://github.com/ICstudy/codex-work-archive/releases/download/v0.1.1/Codex-Work-Archive-v0.1.1.zip)，双击 `Start.html`，点「试读虚构示例」。这一步不读本机聊天。

## 想交给 AI 帮忙

把这段话发给可以操作你电脑的 AI。

```text
请按 https://github.com/ICstudy/codex-work-archive/blob/v0.1.1/INSTALL.md 帮我准备 Codex Work Archive。
先核对发行包和 Python，只用自带虚构测试验证。不要读或导出我的聊天、改已有记忆库或安装后台任务。
完成后告诉我从哪里启动，怎样只选一篇，聊天和小结分别放在哪里。
```

**给代装的 AI**　下载对应版本及校验文件，核对 SHA-256。解压到独立程序目录，已有同名文件夹时保留原件。检查 Python 版本，运行下方的版本命令与隔离测试。缺少 Python 时说明依赖，按机器所有者允许的方式解决。仅准备程序时不要运行 `scan`、`menu`、`init`、`save`、`audit`、`repair`、`project` 或 `watch`。需要另行读取、保存或持续更新时，以当次明确范围为准。不要将聊天、标题、完整路径、账号或日志发回聊天窗口。

完成后说明运行位置、测试结果和跳过项，并告诉用户以下三点。

- 在哪里打开 `Start.html` 试读，在哪里启动 `Run.cmd`、`Run.command` 或菜单。
- 预览后输入一个短编号即可保存一篇，回车退出。输入 `ALL` 会保存全部未排除的可用主会话。
- 私人聊天位于 `Chat-Archive/Codex-Work/`。单独整理并确认的小结才放进 `AI-Memory/Projects/`。两者都是明文。

## 自己运行

### 1. 下载与核对

从 [Releases](https://github.com/ICstudy/codex-work-archive/releases/tag/v0.1.1) 获取完整 ZIP 和 `SHA256SUMS.txt`。在下载目录用对应命令核对文件摘要。GitHub 自动生成的 “Source code” 包和完整分发包的压缩元数据不同，不应直接比较它们的 ZIP 哈希。

macOS

```sh
shasum -a 256 -c SHA256SUMS.txt
```

Linux

```sh
sha256sum -c SHA256SUMS.txt
```

Windows PowerShell

```powershell
Get-FileHash -Algorithm SHA256 .\Codex-Work-Archive-v0.1.1.zip
Get-Content .\SHA256SUMS.txt
```

Windows 请先选择“全部解压缩”。保留程序的目录结构。把程序和归档放在两个不同的文件夹。如果已有本地记忆库，不要把程序解压到库里。

### 2. 检查运行环境

使用 [Python](https://www.python.org/downloads/) 3.9+。建议选择带 SQLite 和 Zstandard 支持的较新版本。在包含 `archive.py` 的文件夹打开终端。Windows 可将下方的 `python3` 换成 `py -3`，也可以用已安装的 `python`。

```sh
python3 --version
python3 -B archive.py --version
python3 -B -m unittest discover -s tests
```

预期程序版本为 `0.1.1`。测试仅使用临时的虚构对话和临时目录。没有压缩解码器时相关测试会明确标为跳过。常规 JSONL、gzip 和 SQLite 不需要安装第三方 Python 包。

### 3. 只选一篇试用

```sh
python3 -B archive.py menu
```

也可使用包内的 `Run.command` 或 `Run.cmd`。macOS 如限制直接双击脚本，请在终端核对源码并使用上面的命令，无需降低系统安全设置。

1. 私人目录直接回车采用默认值，或输入一个自己的本地目录。不要选程序目录、Git 仓库或公开同步的文件夹。
2. 默认不显示正文。需要按开头辨认时，在私人屏幕上输入 `y`。
3. 输入一条短编号。用 `Index.md` 找到保存的对话，与客户端核对几句原话。再次保存同一篇，确认“未改写”增加。
4. 想在旧对话接着聊时，下次用同一目录和编号再采集。想结束，退出菜单或停止前台命令即可。

## 升级和停用

新版本解压到另一目录，先看变更和格式说明，再用虚构测试验证。私人目录请自行备份，保留旧版和原始文件。如果遇到校验不符，请先比对两份内容。

**从 v0.1.0 升级**　先按 Ctrl+C 停止旧版 `watch`。原 Markdown 格式不变。如果有压缩日志，请先确认当前 Python 能解码。以下示例在原默认目录核对一组对话，先把短编号换成自己的。用过 `--root` 时，四条命令都要指定同一目录。用过 `--source` 或排除文件时，前三条也要沿用原参数。

```sh
python3 -B archive.py audit --only 0123456789abcdef

# 确认缺口与范围，且没有冲突后再执行
python3 -B archive.py repair --only 0123456789abcdef
python3 -B archive.py audit --only 0123456789abcdef
python3 -B archive.py verify
```

只有原先就要保存全部可用主会话时，才把 `--only 短编号` 换成 `--all`。补漏会新增此前没有收录的页。首次核对发现差异会返回 1，请先看[核对结果和备份](docs/Guide.md#核对历史和补漏)。遇到禁存提示请单独核查旧副本。

按 Ctrl+C 停止前台更新，关闭阅读页即可。程序不会配置开机启动。移走程序不影响已有 Markdown，也不会删除聊天、备份、浏览器下载或已分享副本。
