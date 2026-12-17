# 使用指南

[返回首页](../README.md) · [开始使用](../INSTALL.md) · [格式](Format.md) · [隐私](../SECURITY.md)

## 只读检查

在程序目录下打开终端。Windows 可将 `python3` 换成 `py -3`。不带命令时默认执行 `scan`。

```sh
python3 -B archive.py scan
python3 -B archive.py scan --json
python3 -B archive.py scan --titles
```

前两条会显示短编号、日期和数量。最后一条会在终端显示首句，可能包含隐私。JSON 模式不显示首句。扫描需要读取所选范围，消息在本地处理。预览不写入归档。

### 来源

默认读取当前用户的 `CODEX_HOME`，未设置时查看用户主目录下的 `.codex`。Windows 在默认位置没有会话目录时，还会检查受支持应用包下的几个常用位置。遇到多个候选目录请明确指定。一次只读一份本机配置，避免把不同用户的数据混在一起。

```sh
python3 -B archive.py scan --source "本机配置目录"
```

将引号里的文字替换为真实位置。选包含 `sessions` 或 `archived_sessions` 的上一级，后续采集也传同一个 `--source`。不会通过浏览器、Cookie、网页登录或云端接口获取聊天。不同客户端版本的记录方式可能不同。

## 选择与排除

短编号来自来源 ID，正文文件名不包含首句。下方编号均为示例。多段续聊在预览中可能显示同一选择编号，选它一次即可。

```sh
python3 -B archive.py save --only 0123456789abcdef
python3 -B archive.py save --only 0123456789abcdef --only fedcba9876543210
python3 -B archive.py save --all --exclude 0123456789abcdef
```

排除较多时，自己在程序目录以外新建 UTF-8 文本文件，每行一个短编号或完整会话 UUID，忽略空行和以 `#` 开头的注释。文件也要妥善保管。

```sh
python3 -B archive.py save --all --exclude-file "排除文件路径"
python3 -B archive.py watch --all --exclude-file "排除文件路径" --interval 300
```

`watch` 只在前台运行。每轮重新读取排除文件。间隔至少 30 秒，按 Ctrl+C 结束。休眠或关机期间没有采集，下次运行会重新检查仍然可读的记录。部分错误会终止进程，请核对结果后再运行。程序不会自动删除任何旧归档。排除范围仅对此命令生效。

## 自定义位置

`--root` 选择私人工作目录。想与已有库衔接时，选 `AI-Memory` 的上一级。加引号可处理目录名里的空格。建议使用绝对路径，避免换目录后出现多个副本。

```sh
python3 -B archive.py save --only 0123456789abcdef --root "私人工作目录"
python3 -B archive.py verify --root "私人工作目录"
```

`verify` 对照本地索引、每篇正文的校验值和续聊链接。它不访问来源，不能证明客户端全部消息都已收齐。重要记录请另外对照本机客户端。新增、更新和未改写统计的是文件数，续聊分段可能有多篇文件。

## 阅读和交接

1. 打开程序目录里的 `Start.html`，在 `Chat-Archive/Codex-Work/Chats/` 里多选未修改的 Markdown。不要选索引、记忆库模板或客户端原始日志。每批最多 250 篇、64 MiB。支持校验的现代浏览器才能读取。
2. 输入关键词筛选对话，用箭头切换该篇中的匹配位置。单篇最多高亮前 500 处。要找最新决定时，先留意是否有续聊。
3. 「整理项目交接」需要标题、依据来源和目标，其余选填。手动写下与下次有关的几句。核实发生日期，未知就留空。请勿粘贴整篇聊天、敏感信息或外部嵌入。
4. 核对预览并勾选确认。修改后要重新确认。下载文件默认到浏览器的下载目录，移入自己的 `AI-Memory/Projects/`，或使用下面的检查和保存命令。

```sh
# 可选，在空目录中初始化。已有同名库就跳过此步
python3 -B archive.py init --root "私人工作目录"

# 先检查文件，再明确写入
python3 -B archive.py project "交接文件.md" --root "私人工作目录"
python3 -B archive.py project "交接文件.md" --root "私人工作目录" --reviewed
```

同名文件不会覆盖。校验只能识别部分风险。已有模板、同名项目或个人修改时，请核对后自行合并。只执行最后一条也可以独立创建 `AI-Memory/Projects/`，此时没有其余模板。需要完整空白库请先用 `init`。

## 常见情况

| 提示 | 怎么检查 |
| --- | --- |
| `no_source`、没有会话 | 核对 `--source`、当前用户和客户端是否真的留下了支持的本地记录。子代理、非用户会话和已排除项不会出现在候选列表里 |
| `zstd_unavailable` | 推荐使用带 [compression.zstd](https://docs.python.org/3/library/compression.zstd.html) 的 Python 3.14+。旧版本可在自己选择的虚拟环境安装 [zstandard](https://pypi.org/project/zstandard/)。程序不自动安装。如果只从已登记数据库读取压缩记录，会单独提示 |
| `database_busy`、`changed`、`partial` | 等客户端完成当前写入再试。勿清空 SQLite、WAL、SHM 或手改原始日志 |
| `snapshot_unavailable`、`sqlite_error` | 核对 SQLite 支持和本机权限。在原客户端打开的情况下重试。数据库结构发生变化时先保留旧档 |
| `missing_segment`、`unverified_split`、`split_mismatch`、`boundary` | 暂不接续。检查原设备记录是否齐全，勿按相近文件名强行拼接 |
| `conflicting_copies`、`source_changed` | 同一编号的内容出现分叉或回退。用另一空目录采集，再对照旧记录，不要清空旧档 |
| `edited`、`index_changed`、`unmanaged_file` | 核对手改内容、同步冲突和中断写入。保留现有文件，在新的私人目录重建对照。批注另存 |
| `git_folder`、`private_root`、`link` | 使用私人普通目录，避开程序目录、Git 仓库、记忆库内部和链接 |
| `project_format`、`review_private` | 先核对是否为 v0.2.0 工作台格式的项目交接，再检查日期、字段、链接和敏感信息。手写笔记继续用文本编辑器维护 |

命令返回 0 表示本轮没有报告错误。没有符合条件的对话也可能返回 0，请同时看篇数。返回 1 时查看错误代码，其他无冲突记录可能已经写入。参数错误通常返回 2，Ctrl+C 返回 130。
