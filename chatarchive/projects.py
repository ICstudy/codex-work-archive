"""Import one explicitly reviewed Maintain AI Preferences v0.2.0 project note."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from pathlib import Path

from .privacy import PATTERNS, PRIVATE
from .safeio import (
    PROJECT_BYTES,
    Problem,
    atomic,
    child,
    make_root,
    read,
    validate_root,
)

FIELDS = ("目标与对象", "已选版本与保留项", "决定与原因", "验证与缺口", "下一步与例外")
RESERVED = re.compile(
    r"^(?:con|prn|aux|nul|(?:com|lpt)[0-9¹²³]|_template|start) *(?:\.|$)", re.I
)


def filename(title):
    name = unicodedata.normalize("NFC", title)
    name = re.sub(
        r'[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\\/:*?"<>|]',
        "-",
        name,
    )
    name = name[:50].strip(". ")
    if not name:
        raise Problem("invalid_name")
    if RESERVED.match(name):
        name = "记录-" + name
    return name + ".md"


def check(value):
    if not value:
        raise Problem("project_format")


def parse_project(data: bytes):
    check(len(data) <= PROJECT_BYTES and b"\x00" not in data)
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.removesuffix("\n").split("\n")
    check(len(lines) >= 29)

    def field(index, heading):
        check(lines[index].startswith(heading))
        value = lines[index][len(heading) :]
        check(value.strip() and value == value.strip())
        return value

    title = field(0, "# ")
    check(lines[1] == "" and lines[2] == "- 类别　项目交接")
    for index, label in [(3, "记录日期"), (4, "最近修订"), (5, "发生或确认日期")]:
        date = field(index, "- " + label + "　")
        if index != 5 or date != "未注明":
            try:
                check(dt.date.fromisoformat(date).isoformat() == date)
            except ValueError as exc:
                raise Problem("project_format") from exc
    source = field(6, "- 来源　")
    check(all(len(s.encode("utf-16-le")) <= 280 for s in (title, source)))
    check(lines[7] == "- 状态　项目记录")
    sizes = field(8, "- 字段行数　").split(",")
    check(len(sizes) == len(FIELDS))
    pos = 9
    for i, (label, size) in enumerate(zip(FIELDS, sizes)):
        check(re.fullmatch("0|[1-9][0-9]{0,5}", size))
        check(lines[pos : pos + 3] == ["", "## " + label, ""])
        pos += 3
        count = int(size)
        check(pos + max(1, count) <= len(lines))
        if count:
            value = "\n".join(lines[pos : pos + count])
            check(value and (i != 0 or value.strip()))
        else:
            check(i != 0 and lines[pos] == "未记录")
        pos += max(1, count)
    check(pos == len(lines))
    if (
        "<!-- codex-work-archive" in text
        or re.search(
            r"(?i)!\[|<\s*(?:img|iframe|script|object|video|audio|embed|link|svg)\b",
            text,
        )
        or any(p.search(text) for p, _ in (*PATTERNS, *PRIVATE))
    ):
        raise Problem("review_private")
    return filename(title), text.encode("utf-8")


def import_project(path: Path, root: Path, *, reviewed=False):
    name, data = parse_project(read(path, PROJECT_BYTES))
    base = validate_root(root)
    if not reviewed:
        return "checked"
    # Never search, change or install any existing templates or skills.
    target = child(child(make_root(base), "AI-Memory"), "Projects") / name
    atomic(target, data)
    return "saved"


# SHA-256 checksums of the six unmodified, public v0.2.0 starter files.
# Normalizing CRLF also supports checkouts with automatic newline conversion.
TEMPLATES = {
    "Start.md": "12c27a34c4b7682bd6aebc9795800b412d24fba9e96eae768544a4df8d88d028",
    "Projects/_template.md": "17f1eb7d9b60e13db8772868a117d8742254a06bf1e01d67696bb2a4250766f2",
    "Preferences/_template.md": "b0d26c26c81cff835bac3f23e9ba88131c2c84095744055796ba61a4019ef1cf",
    "Context/_template.md": "675e1dcae5876670bb0e487e2f597c3cfaec619cc5c9782a03235e60b2e45f91",
    "Cases/_template.md": "0b5d7b4566441dc97f9d589273ebdfe65fe4e5c7b35e0b98a4b54ab5a5b79084",
    "Methods/_template.md": "a26b9f2bce57730adb84e2c60a98e445a58bc8e5ca9f0986547cf8d7a42b6d52",
}


def initialize(root: Path):
    """Create an empty companion library. Never merge into an existing one."""
    import hashlib

    from .safeio import folder, present

    base = validate_root(root)
    library = base / "AI-Memory"
    if present(library):
        raise Problem("library_exists")
    source = folder(
        folder(Path(__file__).resolve().parents[1] / "templates") / "AI-Memory"
    )
    data = {}
    for rel, expected in TEMPLATES.items():
        folder((source / rel).parent)
        raw = read(source / rel, PROJECT_BYTES).replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != expected:
            raise Problem("template_changed")
        data[rel] = raw
    make_root(base)
    library.mkdir(mode=0o700)
    folder(library)
    for name, raw in data.items():
        target = library / name
        if target.parent != library:
            child(library, target.parent.name)
        atomic(target, raw)
    return len(data)
