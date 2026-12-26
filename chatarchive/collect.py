"""Discover one local profile, reconcile mirrors and verify split histories."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .events import (
    FILE_ID,
    UUID,
    Message,
    alias,
    from_file,
    header,
    is_internal,
    physical_digest,
)
from .history import History, catalog, connection, latest
from .privacy import Excluded
from .safeio import Problem, folder, guarded, present, stamp

# On Windows ctime may represent creation, so a same-size rewrite can restore
# the original mtime without changing any field in the ordinary stat key.
VERIFY_CONTENT = os.name == "nt"
SPLIT = re.compile(
    "(" + UUID.pattern + ")_(" + UUID.pattern + r")\.jsonl(?:\.(?:gz|zst|zstd))?$", re.I
)


@dataclass
class Chat:
    code: str
    messages: list[Message]
    archived: bool = False
    parent: str = ""
    keep: int = 0


@dataclass
class Scan:
    chats: list[Chat] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    issues: dict = field(default_factory=dict)


@dataclass
class Log:
    path: Path
    key: str
    archived: bool
    info: dict
    initial: tuple
    decoded: tuple | None = None
    verify_content: bool = False
    digest: bytes = b""

    def stable(self):
        if stamp(self.path) != self.initial:
            raise Problem("changed")


def profile(source=None):
    if source is not None or os.environ.get("CODEX_HOME"):
        return folder(guarded(Path(source or os.environ["CODEX_HOME"])))
    default = Path.home() / ".codex"
    if default.is_dir() and any(
        (default / n).is_dir() for n in ("sessions", "archived_sessions")
    ):
        return folder(guarded(default))
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "Packages"
        options = []
        for mask in ("OpenAI.ChatGPT*", "OpenAI.Codex*"):
            for app in base.glob(mask):
                for rel in (
                    "LocalCache/Local/.codex",
                    "LocalCache/Roaming/.codex",
                    "LocalState/.codex",
                    "LocalCache/Local/Codex/.codex",
                ):
                    p = app / rel
                    if (p / "sessions").is_dir() or (p / "archived_sessions").is_dir():
                        options.append(p)
        if len(options) > 1:
            raise Problem("multiple_profiles")
        if options:
            return folder(guarded(options[0]))
    if not default.is_dir():
        raise Problem("no_source")
    return folder(guarded(default))


def files(home):
    def fail(exc):
        raise exc

    for name in ("sessions", "archived_sessions"):
        base = home / name
        if not present(base):
            continue
        folder(base)
        for root, dirs, items in os.walk(base, onerror=fail, followlinks=False):
            for d in dirs:
                folder(Path(root) / d)
            for item in sorted(items):
                found = FILE_ID.search(item)
                if found:
                    yield (
                        Path(root) / item,
                        found["id"].lower(),
                        name == "archived_sessions",
                    )


def code_for(value):
    value = value.lower()
    if UUID.fullmatch(value):
        return alias(value)
    if re.fullmatch("[0-9a-f]{16}", value):
        return value
    raise Problem("invalid_selection")


def locate(home, rows, only, excluded, result):
    """Use the catalog or a two-ID filename as a hint. Metadata must agree."""
    links = {}
    for owner, row in rows.items():
        location = row.get("rollout_path") or ""
        ref = FILE_ID.search(Path(location).name)
        if ref and ref["id"].lower() != owner:
            key = ref["id"].lower()
            if key in rows or links.setdefault(key, owner) != owner:
                raise Problem("ambiguous_owner")
    groups = defaultdict(list)
    blocked = set()
    known = set()
    for path, key, archived in files(home):
        match = SPLIT.search(path.name)
        owner = links.get(key, match[1].lower() if match else key)
        code = alias(owner)
        known.add(key)
        if only and code not in only:
            continue
        if code in excluded or alias(key) in excluded:
            blocked.add(owner)
            continue
        row = rows.get(owner, {})
        if is_internal(row):
            blocked.add(owner)
            continue
        try:
            if match and (match[1].lower() != owner or key == owner or key in rows):
                raise Problem("ambiguous_owner")
            initial = stamp(path)
            claimed, info = header(path)
            if claimed != owner:
                blocked.add(claimed)
                raise Problem("identity")
            if is_internal(info):
                blocked.add(owner)
                continue
            groups[owner].append(Log(path, key, archived, info, initial))
        except Exception as exc:
            blocked.add(owner)
            result.issues[code] = reason(exc)
    for owner, row in rows.items():
        if only and alias(owner) not in only:
            continue
        if owner in blocked or alias(owner) in excluded or is_internal(row):
            continue
        if (
            owner not in groups
            and row.get("thread_source") == "user"
            and owner not in known
        ):
            if owner in links.values():
                result.issues[alias(owner)] = "missing_segment"
            else:
                groups[owner] = []
        if owner in groups and owner in links.values():
            needed = {k for k, v in links.items() if v == owner}
            if not needed <= {x.key for x in groups[owner]}:
                blocked.add(owner)
                result.issues[alias(owner)] = "missing_segment"
    result.stats["skipped"] = len(blocked)
    return {owner: logs for owner, logs in groups.items() if owner not in blocked}


def read_piece(log, stats):
    """Cache only the decoded immutable message sequence and logical length."""
    if log.decoded is None:
        digest = hashlib.sha256() if log.verify_content else None
        lines, _, size, _ = from_file(log.path, log.info, digest=digest)
        if digest is not None:
            log.digest = digest.digest()
        log.decoded = tuple(lines), size
    else:
        messages, size = log.decoded
        lines = list(messages)
        stats["cache_hits"] += 1
    log.stable()
    return lines, size


def verified_copy(logs, db, stats):
    """Match one projection against the most complete compatible mirror."""
    copies = [read_piece(log, stats) for log in logs]
    best, _ = max(copies, key=lambda pair: len(pair[0]))
    if any(lines != best[: len(lines)] for lines, _ in copies):
        raise Problem("conflicting_copies")
    matched = 0
    if db:
        # A stale projection can also contain an opt-out. Never cache a DB verdict.
        key = logs[0].key
        progress = db.progress(key)
        projected = db.messages(key)
        if projected == best:
            if progress:
                matched = sum(
                    size == progress[0] and lines == best for lines, size in copies
                )
        else:
            # Missing rows are recoverable even at equal offsets. Reordered or
            # conflicting rows, including a DB ahead of a truncated log, are not.
            remaining = iter(best)
            if not all(item in remaining for item in projected):
                raise Problem("projection_mismatch")
            if progress or projected:
                stats["projection_recovered"] += 1
    if matched:
        stats["sqlite"] += matched
    if matched < len(copies):
        stats["log"] += len(copies) - matched
    return best


def registered(log, location):
    expected = Path(location or "")
    if expected == log.path:
        return True
    # A catalog can retain the exact original filename after compression.
    return (
        log.path.suffix.lower() in (".gz", ".zst", ".zstd")
        and log.path.with_suffix("") == expected
        and not present(expected)
    )


def continuation(owner, logs, row, db):
    """Prove the exact cut. Keep the original separately for traceability."""
    if len(logs) != 2 or not db or row.get("thread_source") != "user":
        raise Problem("unverified_split")
    orig, extra = sorted(logs, key=lambda log: log.key != owner)
    base = extra.info.get("history_base")
    if not isinstance(base, dict):
        raise Problem("unverified_split")
    stop, offset = base.get("end_ordinal_exclusive"), base.get("end_byte_offset")
    if not (
        orig.key == owner
        and extra.key != owner
        and orig.info.get("history_base") is None
        and row.get("history_mode") == "paginated"
        and row.get("source") == orig.info.get("source")
        and base.get("thread_id") == owner
        and type(stop) is int
        and stop > 0
        and type(offset) is int
        and offset > 0
        and registered(extra, row.get("rollout_path"))
    ):
        raise Problem("unverified_split")
    for attr in ("source", "creator_user_id", "creator_account_id", "account_scoped"):
        if orig.info.get(attr) != extra.info.get(attr):
            raise Problem("unverified_split")
    for log, start, cut in ((orig, 0, (stop, offset)), (extra, stop, None)):
        meta = log.info
        if not (
            meta.get("id") == meta.get("session_id") == owner
            and meta.get("thread_source") == "user"
            and meta.get("history_mode") == "paginated"
            and not any(
                v
                for k, v in meta.items()
                if k.startswith(("fork", "parent_", "origin_thread"))
            )
        ):
            raise Problem("unverified_split")
        lines, end, size, count = from_file(log.path, meta, first=start, cut=cut)
        if (
            not lines
            or not db.segment_matches(log.key, start, end, size)
            or db.messages(log.key) != lines
        ):
            raise Problem("split_mismatch")
        if log is orig:
            before, keep = lines, count
        else:
            after = lines
    prefix = db.messages(owner, stop=stop)
    if prefix != before[:keep]:
        raise Problem("split_mismatch")
    if (
        not prefix
        or prefix[-1].ts > after[0].ts
        or not any(m.role == "user" for m in after)
        or set(before).intersection(after)
    ):
        raise Problem("ambiguous_split")
    orig.stable()
    extra.stable()
    if not registered(extra, row.get("rollout_path")):
        raise Problem("changed")
    archived = bool(row.get("archived"))
    return [
        Chat(alias(owner), before, archived or orig.archived),
        Chat(
            alias(extra.key),
            after,
            archived or extra.archived,
            alias(owner),
            len(prefix),
        ),
    ]


def conversation(owner, logs, row, db, stats):
    if not logs:
        if not db or not db.progress(owner):
            raise Problem("missing_log")
        lines = db.messages(owner)
        stats["database_only"] += 1
        return [Chat(alias(owner), lines, bool(row.get("archived")))]
    if any(
        piece.key != owner and piece.info.get("history_base") is not None
        for piece in logs
    ):
        return continuation(owner, logs, row, db)
    by_key = defaultdict(list)
    for log in logs:
        if log.key != owner and not SPLIT.search(log.path.name):
            raise Problem("unverified_split")
        by_key[log.key].append(log)
    if owner not in by_key:
        raise Problem("missing_segment")
    order = [owner] + sorted(
        set(by_key) - {owner}, key=lambda k: min(piece.path.name for piece in by_key[k])
    )
    merged, seen = [], set()
    for key in order:
        best = verified_copy(by_key[key], db, stats)
        # Deduplicate mirrors across files, not repeated human messages.
        new = [m for m in best if m not in seen]
        if merged and new and new[0].ts < merged[-1].ts:
            raise Problem("segment_order")
        merged.extend(new)
        seen.update(new)
    for log in logs:
        log.stable()
    if len(order) > 1:
        stats["merged_segments"] += len(order) - 1
    return [
        Chat(
            alias(owner),
            merged,
            bool(row.get("archived")) or any(piece.archived for piece in logs),
        )
    ]


def reason(exc):
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "permission"
    if isinstance(exc, FileNotFoundError):
        return "missing_file"
    if isinstance(exc, sqlite3.Error):
        return "sqlite_error"
    if isinstance(exc, OSError):
        return "io_error"
    if isinstance(
        exc, (ValueError, KeyError, TypeError, AttributeError, EOFError, OverflowError)
    ):
        return "invalid_log"
    return "unexpected_error"


def scan(home, only=(), exclude=(), cache=None):
    """A watch process may reuse sanitized messages, never a previous scan verdict."""
    prior = cache.copy() if cache is not None else {}
    if cache is not None:
        cache.clear()
    budget = 16 * 1024 * 1024  # count characters plus a per-message allowance
    only = {code_for(c) for c in only}
    excluded = {code_for(c) for c in exclude}
    result = Scan()
    home = folder(guarded(home))
    rows = catalog(home)
    groups = locate(home, rows, only, excluded, result)
    if not rows and not any(
        present(home / n) for n in ("sessions", "archived_sessions")
    ):
        raise Problem("no_source")
    with contextlib.ExitStack() as stack:
        db = None
        path = latest(home, "thread_history")
        if path and groups:
            try:
                db = History(stack.enter_context(connection(path)))
            except (sqlite3.Error, Problem, OSError) as exc:
                result.issues["history"] = reason(exc)
        for owner, logs in sorted(groups.items()):
            code = alias(owner)
            try:
                for log in logs:
                    log.verify_content = VERIFY_CONTENT and cache is not None
                    saved = prior.pop(log.path, None)
                    if saved and saved[0] == log.initial:
                        if log.verify_content and physical_digest(log.path) != saved[1]:
                            continue
                        log.digest, log.decoded = saved[1:]
                pages = conversation(owner, logs, rows.get(owner, {}), db, result.stats)
                if not any(m.role == "user" for page in pages for m in page.messages):
                    result.stats["empty"] += 1
                    continue
                result.chats.extend(pages)
                if cache is not None and "history" not in result.issues:
                    for log in logs:
                        if log.decoded is None:
                            continue  # Direct continuations are always revalidated.
                        cost = 256 + sum(64 + len(m.text) for m in log.decoded[0])
                        if cost <= budget and len(cache) < 4096:
                            cache[log.path] = log.initial, log.digest, log.decoded
                            budget -= cost
            except Excluded:
                result.stats["excluded"] += 1
            except Exception as exc:
                result.issues[code] = reason(exc)
    found = {c.code for c in result.chats}
    for missing in only - found - excluded:
        result.issues.setdefault(missing, "not_available")
    if len(found) != len(result.chats):
        raise Problem("duplicate_identity")
    return result
