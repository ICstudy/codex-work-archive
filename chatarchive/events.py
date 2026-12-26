"""Read only public-facing message events, including older JSONL formats."""

from __future__ import annotations

import contextlib
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

from .privacy import INTERNAL, visible_text
from .safeio import Problem, sha, stamp

UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
FILE_ID = re.compile(
    r"(?P<id>" + UUID.pattern + r")\.jsonl(?:\.(?:gz|zst|zstd))?$", re.I
)
FINAL = (None, "", "final_answer", "finalAnswer", "final")
MAX_ROW = 64 * 1024 * 1024
MAX_CHAT = 32 * 1024 * 1024


def alias(identifier: str) -> str:
    if not UUID.fullmatch(identifier):
        raise Problem("invalid_id")
    return sha(("codex-work:" + identifier.lower()).encode())[:16]


def millis(value) -> int:
    if isinstance(value, str):
        # ISO strings with Z or explicit timezone. Interpret naive logs as UTC.
        day = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if not day.tzinfo:
            day = day.replace(tzinfo=dt.timezone.utc)
        return int(round(day.timestamp() * 1000))
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return int(value if value > 10**11 else value * 1000)
    raise Problem("missing_time")


@dataclass(frozen=True)
class Message:
    role: str
    text: str
    ts: int

    @property
    def utc(self):
        t = dt.datetime.fromtimestamp(self.ts // 1000, dt.timezone.utc)
        return t.strftime("%Y-%m-%d %H:%M:%S") + f".{self.ts % 1000:03d}Z"


def is_internal(meta) -> bool:
    origin = meta.get("source", "")
    if isinstance(origin, str) and origin.startswith("{"):
        origin = json.loads(origin)
    blocked = {
        "subagent",
        "subagentthread",
        "guardianreview",
        "memoryconsolidation",
        "automation",
        "system",
        "scheduledtask",
        "internal",
        "review",
    }

    def normal(s):
        return re.sub(r"[_ -]", "", str(s).lower())

    names = list(origin) if isinstance(origin, dict) else [origin]
    return bool(
        any(normal(n) in blocked for n in names)
        or meta.get("thread_source") not in (None, "", "user")
        or meta.get("agent_role")
        or meta.get("agent_nickname")
        or meta.get("agent_path") not in (None, "", "/", "root", "/root")
    )


def content(items):
    parts, media = [], 0
    for item in items or ():
        t = str(item.get("type", "")).lower()
        if t in ("text", "input_text", "output_text"):
            text = item.get("text", "")
            if text.strip().casefold().startswith(INTERNAL):
                continue
            if text:
                parts.append(text)
        elif t in (
            "input_image",
            "image",
            "localimage",
            "local_image",
            "input_audio",
            "file",
            "attachment",
        ):
            media += 1
    if media:
        parts.append(f"〔附件 × {media}〕")
    return "\n".join(parts)


def visible(item):
    kind = item.get("type", "").lower()
    if kind == "usermessage":
        return "user", content(item.get("content"))
    if (
        kind == "agentmessage"
        and item.get("phase") in FINAL
        and item.get("recipient") in (None, "all")
    ):
        return "assistant", item.get("text") or content(item.get("content"))
    if kind == "plan" and item.get("text"):
        return "assistant", "[方案]\n" + item["text"]
    return None


def message(pair, timestamp):
    if not pair:
        return None
    role, raw = pair
    if len(raw) > MAX_CHAT:
        raise Problem("too_large")
    text = visible_text(role, raw)
    if not text:
        return None
    m = Message(role, text, millis(timestamp))
    if not 0 < m.ts < 253402300800000:
        raise Problem("missing_time")
    return m


def _zstd_blocks(raw):
    """Require every frame trailer, including those with no JSON after them."""
    try:
        from compression import zstd
    except ImportError:
        try:
            import zstandard as zstd
        except ImportError as exc:
            raise Problem("zstd_unavailable") from exc

        def new_frame():
            return zstd.ZstdDecompressor().decompressobj()
    else:
        new_frame = zstd.ZstdDecompressor

    frame = None
    try:
        # Bound the input supplied to a single call even for highly repetitive logs.
        while block := raw.read(1024):
            while block:
                if frame is None:
                    frame = new_frame()
                yield frame.decompress(block)
                if not frame.eof:
                    break
                block = frame.unused_data
                frame = None
    except zstd.ZstdError as exc:
        raise Problem("invalid_compression") from exc
    if frame is not None:
        raise Problem("invalid_compression")


class _BlockReader(io.RawIOBase):
    """Expose a chunk iterator through bounded BufferedReader.readline()."""

    def __init__(self, blocks):
        self.blocks = blocks
        self.pending = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, target):
        while not self.pending:
            chunk = next(self.blocks, None)
            if chunk is None:
                return 0
            self.pending = memoryview(chunk)
        count = min(len(target), len(self.pending))
        target[:count] = self.pending[:count]
        self.pending = self.pending[count:]
        return count


@contextlib.contextmanager
def _physical_file(path):
    """Observe the open file and its path separately from any decoded offsets."""
    initial = stamp(path)
    with path.open("rb") as raw:

        def check():
            s = os.fstat(raw.fileno())
            if (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) != initial:
                raise Problem("changed")

        check()
        yield raw
        check()
        if stamp(path) != initial:
            raise Problem("changed")


def _hashed_blocks(raw, digest):
    while chunk := raw.read(256 * 1024):
        digest.update(chunk)
        yield chunk


def physical_digest(path):
    digest = hashlib.sha256()
    with _physical_file(path) as raw:
        for _ in _hashed_blocks(raw, digest):
            pass
    return digest.digest()


@contextlib.contextmanager
def stream(path: Path, digest=None):
    ext = path.suffix.lower()
    with _physical_file(path) as raw, contextlib.ExitStack() as stack:
        if digest is not None:
            # Bind the cache digest to exactly the bytes supplied to the decoder.
            raw = stack.enter_context(
                io.BufferedReader(_BlockReader(_hashed_blocks(raw, digest)))
            )
        if ext in (".zst", ".zstd"):
            reader = stack.enter_context(
                io.BufferedReader(_BlockReader(_zstd_blocks(raw)))
            )
        elif ext == ".gz":
            reader = stack.enter_context(gzip.GzipFile(fileobj=raw, mode="rb"))
        else:
            reader = raw
        try:
            yield reader
        except (gzip.BadGzipFile, zlib.error, EOFError) as exc:
            raise Problem("invalid_compression") from exc


def header(path):
    with stream(path) as file:
        line = file.readline(8 * 1024 * 1024 + 1)
        if not line or len(line) > 8 * 1024 * 1024:
            raise Problem("header")
        meta = json.loads(line)
    if meta.get("type") != "session_meta":
        raise Problem("header")
    info = meta["payload"]
    ids = {k.lower() for k in (info.get("id"), info.get("session_id")) if k}
    if len(ids) != 1 or not UUID.fullmatch(next(iter(ids))):
        raise Problem("identity")
    return ids.pop(), info


def from_file(path, expected, *, first=None, cut=None, digest=None):
    """Prefer completed items over their two log mirrors, separately per turn.

    When first is set, verify every ordinal, a possible continuation byte boundary
    and the metadata. Return the decoded byte count and visible prefix length
    alongside the messages and next ordinal.
    """
    initial = stamp(path)
    groups, current, seen = [], [], {}
    total = offset = 0
    turn = None
    boundary = False
    end = first
    with stream(path, digest) as src:
        while True:
            raw = src.readline(MAX_ROW + 1)
            if not raw:
                break
            if len(raw) > MAX_ROW:
                raise Problem("row_limit")
            if not raw.endswith(b"\n"):
                raise Problem("partial")
            if not raw.strip() and first is None:
                offset += len(raw)
                continue
            row = json.loads(raw)
            kind = row["type"]
            if first is not None:
                if type(row.get("ordinal")) is not int or row["ordinal"] != end:
                    raise Problem("ordinal")
                end += 1
                if cut == (end, offset + len(raw)):
                    boundary = True
            if not offset:
                if kind != "session_meta" or row.get("payload") != expected:
                    raise Problem("header")
            elif kind == "session_meta":
                raise Problem("duplicate_header")
            offset += len(raw)
            if kind not in ("event_msg", "response_item"):
                continue
            p = row["payload"]
            t = p.get("type")
            ts = row.get("timestamp")
            if kind == "event_msg" and t == "task_started":
                if current:
                    groups.append(current)
                current, turn = [], p.get("turn_id")
                continue
            if kind == "event_msg" and t == "thread_rolled_back":
                if current:
                    groups.append(current)
                current = []
                n = p.get("num_turns")
                if type(n) is not int or n <= 0:
                    raise Problem("rollback")
                del groups[-n:]
                continue
            key = None
            if kind == "event_msg" and t == "item_completed":
                item = p.get("item", {})
                pair = visible(item)
                if not pair:
                    continue
                if item.get("id"):
                    key = (p.get("turn_id", turn), item["id"])
                ts = p.get("started_at_ms") or p.get("completed_at_ms") or ts
                priority = 3
            elif kind == "event_msg" and t in ("user_message", "agent_message"):
                if t == "agent_message" and (
                    p.get("phase") not in FINAL
                    or p.get("recipient") not in (None, "all")
                ):
                    continue
                txt = p.get("message") or ""
                if t == "user_message":
                    media = len(p.get("images") or []) + len(
                        p.get("local_images") or []
                    )
                    if media:
                        txt += f"\n〔附件 × {media}〕"
                pair = ("user" if t == "user_message" else "assistant", txt)
                priority = 2
            elif kind == "response_item" and t == "message":
                if p.get("role") not in ("user", "assistant"):
                    continue
                if p.get("phase") not in FINAL or p.get("recipient") not in (
                    None,
                    "all",
                ):
                    continue
                pair = p["role"], content(p.get("content"))
                if (
                    pair[0] == "user"
                    and pair[1].lstrip().startswith("<")
                    and not pair[1]
                    .lstrip()
                    .startswith("<send_user_message_question_reply>")
                ):
                    continue
                priority = 1
            else:
                continue
            msg = message(pair, ts)
            if msg:
                # Normalize (including opt-outs) before skipping duplicate items.
                if key is not None:
                    value = (msg.role, msg.text)
                    if key in seen:
                        if seen[key] != value:
                            raise Problem("item_conflict")
                        continue
                    seen[key] = value
                total += len(msg.text)
                if total > 3 * MAX_CHAT:
                    raise Problem("too_large")
                current.append((priority, msg, cut is not None and end <= cut[0]))
    if cut is not None and not boundary:
        raise Problem("boundary")
    if initial != stamp(path):
        raise Problem("changed")
    groups.append(current)
    output = []
    keep = 0
    for group in groups:
        best = {}
        for level, msg, _ in group:
            best[msg.role] = max(level, best.get(msg.role, 0))
        for level, msg, in_prefix in group:
            if level == best[msg.role]:
                output.append(msg)
                if in_prefix:
                    keep += 1
    return output, end, offset, keep
