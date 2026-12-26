#!/usr/bin/env python3
"""Collect explicitly selected local conversations. With no command, only scan."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# Keep even a read-only scan free of newly written Python cache files.
sys.dont_write_bytecode = True

from chatarchive import __version__  # noqa: E402
from chatarchive.collect import code_for, profile, reason, scan  # noqa: E402
from chatarchive.projects import import_project, initialize  # noqa: E402
from chatarchive.safeio import Problem, read, validate_root  # noqa: E402
from chatarchive.storage import audit, repair, save, summary, verify  # noqa: E402

DEFAULT_ROOT = Path.home() / "AI-Local"
HELP = {
    "template_changed": "空白模板与发布版不符，未创建记忆库。",
    "library_exists": "已有 AI-Memory，未合并、未覆盖。请直接沿用现有库。",
    "no_source": "未找到本机记录。通过 --source 指定包含 sessions 的目录。",
    "no_selection": "请用 --only 选择编号，或用 --all 明确选择全部可用会话。",
    "multiple_profiles": "找到多个本机目录。请用 --source 逐个选择。",
    "git_folder": "输出位置在 Git 仓库中。请另选私人文件夹。",
    "private_root": "请指向独立私人目录，例如 AI-Memory 的上一级。",
    "source_overlap": "归档目录必须与来源目录分开。",
    "link": "遇到符号链接或重解析点。请使用普通目录和文件。",
    "unsafe_file": "遇到特殊文件或硬链接。请检查来源和归档目录。",
    "unmanaged_file": "Chats 内有其他文件。请先将私人批注另存。",
    "not_folder": "请检查所选目录。",
    "network_path": "请选择本机磁盘上的私人文件夹。",
    "database_busy": "数据库正在切换状态。稍后重试。",
    "database_schema": "不识别此数据库格式，请检查客户端版本。",
    "snapshot_unavailable": "暂时无法读取空闲数据库。可打开原客户端后再试。",
    "changed": "来源正在变化，稍后重新采集。",
    "partial": "日志末行未写完，稍后重新采集。",
    "busy": "另一份采集可能正在运行，稍后重试。",
    "permission": "当前用户无法读写所选位置。",
    "missing_file": "找不到文件或目录。请核对来源和输出位置。",
    "source_changed": "来源缩短或与已存消息分叉。旧稿已保留，请在另一空目录核对。",
    "exists": "目标已经存在，未覆盖。请先核对同名文件。",
    "edited": "已有文件的校验不符。请备份后检查，勿直接覆盖。",
    "index_changed": "索引与正文不符。请备份后对照检查。",
    "zstd_unavailable": "压缩记录需要带 zstd 的 Python 3.14+ 或 zstandard 包。",
    "incomplete_source": "来源有异常或只有数据库记录。请用 audit 核对范围，未执行补漏。",
    "invalid_compression": "压缩记录损坏或不完整。请保留原件，核实来源后再试。",
    "projection_mismatch": "日志与数据库的消息有冲突，请核对来源。",
    "item_conflict": "同一消息编号对应不同内容，请核对原始日志。",
    "unverified_split": "续聊归属、登记路径或分段结构无法核实。",
    "split_mismatch": "续聊日志与数据库的进度或消息不一致。",
    "boundary": "续聊位置与解压后的记录边界不一致。",
    "ordinal": "记录序号不连续，无法确认续聊位置。",
    "invalid_selection": "请用 scan 列出的完整短编号，或原会话 UUID。",
    "project_format": "仅接受格式完整的 v0.2.0 项目交接。请用工作台重新导出。",
    "review_private": "检测到疑似私密字段、链接或嵌入内容，请核对后再导出。",
    "too_large": "内容超过大小限制。请查看使用说明。",
    "not_available": "指定会话不可用、已排除或没有用户发言。",
    "selection_conflict": "同一条记录同时出现在选择和排除范围。",
    "invalid_interval": "前台采集间隔至少 30 秒。",
    "empty": "未找到符合条件的用户会话。没有写入文件。",
}


def options():
    parser = argparse.ArgumentParser(
        description="Codex / Work · 只在本地整理可见对话。默认只读。"
    )
    parser.add_argument("--version", action="version", version=__version__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="输出不含正文和路径的 JSON")
    root = argparse.ArgumentParser(add_help=False)
    root.add_argument(
        "--root",
        type=Path,
        default=DEFAULT_ROOT,
        help="私人目录，默认主目录下 AI-Local",
    )
    source = argparse.ArgumentParser(add_help=False)
    source.add_argument("--source", type=Path, help="含 sessions 的本机配置目录")
    select = source.add_mutually_exclusive_group()
    select.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="ID",
        help="只处理所选编号，可重复",
    )
    select.add_argument("--all", action="store_true", help="处理所有未排除的主会话")
    source.add_argument(
        "--exclude", action="append", default=[], metavar="ID", help="跳过编号，可重复"
    )
    source.add_argument(
        "--exclude-file", type=Path, help="本地 UTF-8 排除文件，每行一个编号"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    see = sub.add_parser("scan", parents=[common, source], help="只读预览")
    see.add_argument(
        "--titles", action="store_true", help="终端同时显示首句节选，可能含隐私"
    )
    sub.add_parser(
        "save", parents=[common, source, root], help="保存所选对话，更新旧对话"
    )
    sub.add_parser(
        "audit", parents=[common, source, root], help="只读对照来源与归档，统计缺口"
    )
    sub.add_parser(
        "repair", parents=[common, source, root], help="备份后补齐所选来源的缺页和缺失消息"
    )
    watch = sub.add_parser(
        "watch", parents=[common, source, root], help="前台定期增量更新，Ctrl+C 结束"
    )
    watch.add_argument("--interval", type=int, default=300, help="间隔秒数，默认 300")
    sub.add_parser(
        "verify", parents=[common, root], help="回读核验现有归档，不访问对话来源"
    )
    sub.add_parser(
        "init",
        parents=[common, root],
        help="可选，新建配套的空白 AI-Memory，已有库不变",
    )
    proj = sub.add_parser(
        "project", parents=[common, root], help="检查或保存核对过的交接文件"
    )
    proj.add_argument("note", type=Path, help="已导出的 Markdown 项目交接")
    proj.add_argument(
        "--reviewed",
        action="store_true",
        help="确认内容和范围，存入 AI-Memory/Projects",
    )
    sub.add_parser("menu", parents=[root, source], help="交互预览和采集")
    return parser


def tell(data, json_mode=False):
    if json_mode:
        print(json.dumps(data, ensure_ascii=True, sort_keys=True), flush=True)
    elif "error" in data:
        key = data["error"]
        print(
            f"[{key}] " + HELP.get(key, "操作未完成。请查阅 docs/Guide.md。"),
            file=sys.stderr,
            flush=True,
        )
    elif "templates" in data:
        print("空白 AI-Memory 已创建，包含入口和五类模板。未读取聊天。")
    elif "project" in data:
        print(
            "已存入 AI-Memory/Projects。原聊天未复制到记忆库。"
            if data["project"] == "saved"
            else "格式检查通过，尚未保存。核对正文后可加 --reviewed。"
        )
    elif "verified" in data:
        print(f"核验通过　{data['verified']} 篇，共 {data['messages']} 条。")
    else:
        print(
            {"scan": "只读预览", "audit": "只读核对", "repair": "补漏结果"}.get(
                data["mode"], "采集结果"
            ),
            f"　{data['pages']} 篇　{data['messages']} 条　异常 {len(data['issues'])} 项",
        )
        if "matched" in data:
            print(
                f"核对时一致 {data['matched']} 篇　缺页 {data['new']} 篇　"
                f"可更新 {data['repairable']} 篇　冲突 {data['conflicts']} 篇"
            )
            print(
                f"可补消息 {data['missing_messages']} 条（含缺页）　"
                f"未纳入核对的旧页 {data['retained']} 篇"
            )
            if data["backups"]:
                print(
                    f"已备份 {data['backups']} 个明文文件，"
                    "位于 Chat-Archive/Codex-Work/Backups/。"
                )
        if "created" in data and data["mode"] != "audit":
            print(
                f"新增 {data['created']}　更新 {data['updated']}　"
                f"未改写 {data.get('unchanged', data.get('matched', 0))}"
            )
        stats = data["stats"]
        if stats.get("projection_recovered"):
            print("数据库漏记了部分消息，本轮已按原始日志核对。")
        if stats.get("database_only"):
            print("有会话只有数据库记录，未找到对应日志。")
        if stats.get("excluded"):
            print(f"按消息中的不保存要求跳过 {stats['excluded']} 组。")
        if not data["pages"]:
            print(HELP["empty"])
        for item in data.get("items", []):
            print(
                item["id"],
                item["last"][:10],
                str(item["messages"]).rjust(5),
                "条",
                item.get("title", ""),
            )
        for key, issue in data["issues"].items():
            print(f"[{key}] {issue}　" + HELP.get(issue, "请检查来源，稍后重试。"))
        if data["mode"] == "audit" and data["conflicts"]:
            print("旧页与来源冲突，未改写。请用 --only 缩小核对范围。")
        if data["mode"] not in ("scan", "audit") and data["pages"]:
            print(
                "打开私人目录下的 Chat-Archive/Codex-Work/Index.md 查看。", flush=True
            )


def capture(args, preview=False, cache=None):
    if not preview and not (args.only or args.all):
        raise Problem("no_selection")
    exclude = list(args.exclude)
    if args.exclude_file:
        exclude += [
            s.strip()
            for s in read(args.exclude_file, 1024**2).decode("utf-8-sig").splitlines()
            if s.strip() and not s.lstrip().startswith("#")
        ]
    if set(map(code_for, exclude)).intersection(map(code_for, args.only)):
        raise Problem("selection_conflict")
    home = profile(args.source)
    if not preview:
        validate_root(args.root, home)
    result = scan(home, args.only, exclude, cache=cache)
    data = dict(
        version=__version__,
        mode="scan" if preview else args.command,
        pages=len(result.chats),
        messages=sum(len(c.messages) for c in result.chats),
        stats=dict(result.stats),
        issues=result.issues,
    )
    if preview:
        items = []
        for page in sorted(result.chats, key=lambda c: c.messages[-1].ts, reverse=True):
            item = dict(
                id=page.parent or page.code,
                last=page.messages[-1].utc,
                messages=len(page.messages),
                archived=page.archived,
                continuation=bool(page.parent),
            )
            if getattr(args, "titles", False) and not getattr(args, "json", False):
                item["title"] = summary(page)
            items.append(item)
        data["items"] = items
    elif args.command in ("audit", "repair"):
        check = audit if args.command == "audit" else repair
        data.update(check(result, args.root, home))
        tell(data, args.json)
        incomplete = result.issues or result.stats["database_only"] or not result.chats
        differences = data["new"] or data["repairable"] or data["conflicts"]
        return int(bool(incomplete or (args.command == "audit" and differences)))
    else:
        data.update(save(result, args.root, home))
    tell(data, getattr(args, "json", False))
    return 1 if result.issues else 0


def menu(args):
    print("Codex / Work · 本机聊天归档", __version__)
    print("聊天将以明文留在私人目录。不要使用代码仓库或公开同步目录。")
    print("当前私人目录", args.root)
    change = input("回车沿用，或输入其他本地目录　").strip()
    if change:
        args.root = Path(change.strip('"'))
    args.titles = (
        input("预览时显示对话首句？仅本人可见时输入 y　").strip().lower() == "y"
    )
    status = capture(args, preview=True)
    print("预览结束，尚未保存。输入编号可保存一篇，多个编号用空格隔开。")
    pick = input("归档全部请输入 ALL，直接回车退出　").strip()
    if not pick:
        return status
    args.all = pick == "ALL"
    args.only = [] if args.all else pick.split()
    args.command = "save"
    status = capture(args)
    print("私人目录", args.root)
    return status


def run(args):
    if args.command == "init":
        tell(dict(templates=initialize(args.root)), args.json)
    elif args.command == "verify":
        pages, messages = verify(args.root)
        tell(dict(verified=pages, messages=messages), args.json)
    elif args.command == "project":
        state = import_project(args.note, args.root, reviewed=args.reviewed)
        tell(dict(project=state), args.json)
    elif args.command == "menu":
        return menu(args)
    elif args.command == "watch":
        if args.interval < 30:
            raise Problem("invalid_interval")
        if not args.json:
            print("仅在此窗口运行。按 Ctrl+C 结束。")
        # Keep decoded logs only in this foreground process. Refresh every
        # 24 hours even when filesystem timestamps appear unchanged.
        cache = {}
        refresh = time.monotonic() + 86400
        while True:
            if time.monotonic() >= refresh:
                cache.clear()
                refresh = time.monotonic() + 86400
            try:
                if capture(args, cache=cache):
                    cache.clear()
            except Problem as exc:
                cache.clear()
                if str(exc) not in ("changed", "busy", "database_busy"):
                    raise
                tell(dict(error=reason(exc)), args.json)
            time.sleep(args.interval)
    else:
        return capture(args, preview=args.command == "scan")
    return 0


def main(argv=None):
    if os.name != "nt":
        os.umask(0o077)
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if argv is None:
        argv = sys.argv[1:]
    args = options().parse_args(argv or ["scan"])
    try:
        return run(args)
    except (KeyboardInterrupt, EOFError):
        return 130
    except Exception as exc:
        tell(dict(error=reason(exc)), getattr(args, "json", False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
