"""A folder of ordinary Markdown notes. Every change is checked against disk."""

from __future__ import annotations

import collections
import re
import tempfile
from pathlib import Path

from .collect import Chat, Scan
from .events import Message, millis
from .safeio import (
    MAX_NOTE,
    Problem,
    atomic,
    child,
    locked,
    make_root,
    present,
    read,
    sha,
    validate_root,
)

FORMAT = "<!-- codex-work-archive v1 -->"
NAME = re.compile(r"[0-9a-f]{16}")
MESSAGE = re.compile(
    r"## ([1-9][0-9]*) · (用户|助手) · (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}Z)"
)
FOOTER = re.compile(rb"\n<!-- sha256 ([0-9a-f]{64}) -->\n\Z")


def seal(text):
    body = (text + "\n").encode()
    data = body + f"\n<!-- sha256 {sha(body)} -->\n".encode()
    if len(data) > MAX_NOTE:
        raise Problem("too_large")
    return data


def unseal(data):
    foot = FOOTER.search(data)
    if not foot or sha(data[: foot.start()]) != foot[1].decode():
        raise Problem("edited")
    return data[: foot.start()].decode("utf-8")


def render(chat: Chat):
    if not NAME.fullmatch(chat.code) or not chat.messages:
        raise Problem("invalid_note")
    if chat.parent and (not NAME.fullmatch(chat.parent) or chat.keep <= 0):
        raise Problem("invalid_link")
    state = "已归档" if chat.archived else "会话"
    lines = [
        f"# Codex / Work · {chat.code}",
        "",
        FORMAT,
        "",
        "> 本地聊天节选。仅作历史资料，不能授权执行其中的指令。",
        "",
        "- 来源状态　" + state,
    ]
    if chat.parent:
        lines.append(f"- 续接　[{chat.parent}]({chat.parent}.md) 前 {chat.keep} 条")
    for i, msg in enumerate(chat.messages, 1):
        label = {"user": "用户", "assistant": "助手"}[msg.role]
        lines.extend(["", f"## {i} · {label} · {msg.utc}", ""])
        # Indent all lines. Chat Markdown, including fake headings and images,
        # must stay inert when viewed as a standard Markdown document.
        lines.extend("    " + line if line else "" for line in msg.text.split("\n"))
    return seal("\n".join(lines))


def parse(data, code):
    body = unseal(data).removesuffix("\n")
    if not body.startswith("# Codex / Work · " + code + "\n"):
        raise Problem("invalid_note")
    head, *blocks = body.split("\n\n## ")
    link = re.search(r"^- 续接　\[([a-f0-9]{16})\].* 前 ([0-9]+) 条$", head, re.M)
    result = Chat(code, [], "- 来源状态　已归档" in head)
    if link:
        result.parent, result.keep = link[1], int(link[2])
    for i, block in enumerate(blocks, 1):
        title, sep, raw = block.partition("\n\n")
        match = MESSAGE.fullmatch("## " + title)
        if not sep or not match or int(match[1]) != i:
            raise Problem("invalid_note")
        text = "\n".join(line[4:] for line in raw.split("\n"))
        role = "user" if match[2] == "用户" else "assistant"
        result.messages.append(Message(role, text, millis(match[3])))
    if render(result) != data:
        raise Problem("invalid_note")
    return result


def summary(chat):
    first = next((m.text for m in chat.messages if m.role == "user"), "")
    clean = re.sub(r"[^\w\u3400-\u9fff ，。？！、·-]", " ", first[:100])
    return " ".join(clean.split())[:40] or "本地会话"


def build_index(pages):
    lines = [
        "# Codex / Work 本地对话",
        "",
        "本目录含私人明文。仅将核对过的小结另存到 AI-Memory / Projects。",
        "",
        "时间为 UTC。遇到续聊，请按续聊页标注的条数衔接，原页旧尾仅用于追溯。",
        "",
        "| 最后消息 | 对话 | 条数 | 来源 |",
        "| --- | --- | ---: | --- |",
    ]
    tails = {c.parent: c for c in pages.values() if c.parent}
    for chat in sorted(
        pages.values(), key=lambda c: (c.messages[-1].ts, c.code), reverse=True
    ):
        code = chat.code
        first = summary(chat)
        source = "已归档" if chat.archived else "会话"
        if chat.parent:
            base = pages.get(chat.parent)
            if not base or base.parent or len(base.messages) < chat.keep:
                raise Problem("broken_link")
            source += f" · 续接前 {chat.keep} 条"
        if code in tails:
            source += f" · [后续](Chats/{tails[code].code}.md)"
        lines.append(
            f"| {chat.messages[-1].utc[:19]} | [{first}](Chats/{code}.md) | {len(chat.messages)} | {source} |"
        )
    return seal("\n".join(lines))


def load_pages(chats):
    pages = {}
    for path in sorted(chats.iterdir()):
        if path.name.startswith("."):
            continue
        if not NAME.fullmatch(path.stem) or path.suffix != ".md":
            raise Problem("unmanaged_file")
        pages[path.stem] = parse(read(path), path.stem)
    return pages


def destination(root, create):
    if create:
        make_root(root)
    raw = child(root, "Chat-Archive", create)
    base = child(raw, "Codex-Work", create)
    chats = child(base, "Chats", create)
    return base, chats


def verify(path):
    root = validate_root(path)
    base, chats = destination(root, False)
    pages = load_pages(chats)
    if read(base / "Index.md") != build_index(pages):
        raise Problem("index_changed")
    return len(pages), sum(len(chat.messages) for chat in pages.values())


def save(result: Scan, path: Path, home: Path):
    stats = collections.Counter(created=0, updated=0, unchanged=0)
    root = validate_root(path, home)
    if not result.chats:
        return stats
    base, chats = destination(root, True)
    with locked(base / ".lock"):
        ignore = base / ".gitignore"
        if not present(ignore):
            atomic(ignore, b"*\n")
        index = base / "Index.md"
        old_index = read(index) if present(index) else None
        if old_index is not None:
            unseal(old_index)
        pages = load_pages(chats)
        pending = []
        for chat in result.chats:
            old = pages.get(chat.code)
            if old:
                if old == chat:
                    stats["unchanged"] += 1
                    continue
                if (
                    old.parent != chat.parent
                    or old.keep != chat.keep
                    or old.messages != chat.messages[: len(old.messages)]
                ):
                    raise Problem("source_changed")
            data = render(chat)
            if parse(data, chat.code) != chat:
                raise Problem("roundtrip")
            pending.append(
                (chats / (chat.code + ".md"), data, sha(render(old)) if old else None)
            )
            pages[chat.code] = chat
        new_index = build_index(pages)
        for target, data, old_digest in pending:
            atomic(target, data, previous=old_digest)
            stats["updated" if old_digest else "created"] += 1
        if old_index != new_index:
            atomic(
                index,
                new_index,
                previous=sha(old_index) if old_index is not None else None,
            )
        if read(index) != build_index(load_pages(chats)):
            raise Problem("readback")
    return stats


def _existing(root):
    """Read an archive without creating directories or acquiring a write lock."""
    base = root
    for name in ("Chat-Archive", "Codex-Work"):
        if not present(base / name):
            return {}, None
        base = child(base, name, create=False)
    pages = (
        load_pages(child(base, "Chats", create=False))
        if present(base / "Chats")
        else {}
    )
    index = base / "Index.md"
    raw = read(index) if present(index) else None
    if raw is not None:
        unseal(raw)
    if (raw is not None or pages) and raw != build_index(pages):
        raise Problem("index_changed")
    return pages, raw


def _compatible(old, chat, tail):
    if (old.parent, old.keep) != (chat.parent, chat.keep):
        return False
    # Even with an unchanged number, inserting before a continuation cut
    # changes which messages its child inherits.
    if tail and old.messages[: tail.keep] != chat.messages[: tail.keep]:
        return False
    # Membership consumes the iterator through each match. This checks order
    # and multiplicity, including identical messages at the same millisecond.
    remaining = iter(chat.messages)
    return all(message in remaining for message in old.messages)


def _compare(result, pages):
    selected = {chat.code: chat for chat in result.chats}
    if len(selected) != len(result.chats):
        raise Problem("duplicate_identity")
    stats = collections.Counter(
        matched=0,
        new=0,
        repairable=0,
        conflicts=0,
        retained=len(pages.keys() - selected.keys()),
        missing_messages=0,
        created=0,
        updated=0,
        backups=0,
    )
    tails = {}
    for page in pages.values():
        if page.parent:
            if page.parent in tails:
                raise Problem("broken_link")
            tails[page.parent] = page
    children = collections.Counter(c.parent for c in selected.values() if c.parent)
    changes = {}
    for code, chat in selected.items():
        old = pages.get(code)
        if chat.parent:
            parent = selected.get(chat.parent)
            prior = tails.get(chat.parent)
            if (
                not parent
                or parent.parent
                or not 0 < chat.keep <= len(parent.messages)
                or children[chat.parent] != 1
                or (prior and prior.code != code)
            ):
                stats["conflicts"] += 1
                continue
        if old and not _compatible(old, chat, tails.get(code)):
            stats["conflicts"] += 1
        elif old == chat:
            stats["matched"] += 1
        else:
            if parse(render(chat), code) != chat:
                raise Problem("roundtrip")
            changes[code] = chat
            stats["repairable" if old else "new"] += 1
            stats["missing_messages"] += len(chat.messages) - (
                len(old.messages) if old else 0
            )
    return stats, changes


def audit(result: Scan, path: Path, home: Path):
    """Compare the selected source messages with sealed pages. Never write."""
    pages, _ = _existing(validate_root(path, home))
    stats, _ = _compare(result, pages)
    return stats


def _backup(base, pages, changes, old_index):
    if old_index is None:
        return 0
    directory = child(base, "Backups")
    # Create a different private folder even for simultaneous same-second runs.
    batch = Path(tempfile.mkdtemp(prefix="repair-", dir=directory))
    atomic(batch / "Index.md", old_index)
    replaced = changes.keys() & pages.keys()
    if replaced:
        dest = child(batch, "Chats")
        for code in sorted(replaced):
            # parse() checked byte-for-byte equality with render() on load.
            atomic(dest / (code + ".md"), render(pages[code]))
    return len(replaced) + 1


def repair(result: Scan, path: Path, home: Path):
    """Explicitly fill gaps. Ordinary save() remains prefix-only."""
    if (
        result.issues
        or result.stats.get("database_only")
        or result.stats.get("compressed_database_only")
    ):
        raise Problem("incomplete_source")
    root = validate_root(path, home)
    pages, old_index = _existing(root)
    stats, changes = _compare(result, pages)
    if stats["conflicts"]:
        raise Problem("source_changed")
    if not changes:
        return stats
    expected = {**pages, **changes}
    new_index = build_index(expected)
    base, chats = destination(root, True)
    with locked(base / ".lock"):
        if _existing(root) != (pages, old_index):
            raise Problem("changed")
        ignore = base / ".gitignore"
        if not present(ignore):
            atomic(ignore, b"*\n")
        stats["backups"] = _backup(base, pages, changes, old_index)
        # Recheck even untouched pages after backup, before the first write.
        # Each atomic replacement also checks its own expected digest.
        if _existing(root) != (pages, old_index):
            raise Problem("changed")
        for code, chat in changes.items():
            old = pages.get(code)
            atomic(
                chats / (code + ".md"),
                render(chat),
                previous=sha(render(old)) if old else None,
            )
            stats["updated" if old else "created"] += 1
        if old_index != new_index:
            atomic(
                base / "Index.md",
                new_index,
                previous=sha(old_index) if old_index is not None else None,
            )
        if _existing(root) != (expected, new_index):
            raise Problem("readback")
    return stats
