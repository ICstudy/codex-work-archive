"""Optional, read-only projections of local user threads and their message items."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

from .events import MAX_CHAT, UUID, message, visible
from .safeio import Problem, present, regular, stamp


def latest(home: Path, kind: str):
    files = []
    for p in home.glob(kind + "_*.sqlite"):
        if re.fullmatch(kind + r"_\d+\.sqlite", p.name):
            regular(p)
            files.append((int(p.stem.split("_")[-1]), p))
    return max(files)[1] if files else None


def auxiliary(path):
    active = set()
    for ext in ("-wal", "-shm", "-journal"):
        aux = Path(str(path) + ext)
        if present(aux):
            regular(aux)
            active.add(ext)
    if "-journal" in active or len(active) == 1:
        raise Problem("database_busy")
    return active


def quiet_view(path):
    """Open an idle WAL database without asking SQLite to create sidecars."""
    before = stamp(path)
    if auxiliary(path):
        raise Problem("database_busy")
    con = None
    try:
        if sys.platform == "darwin":
            # APFS copy-on-write. The clone has a private, short-lived name.
            import ctypes

            clone = ctypes.CDLL(None, use_errno=True).clonefile
            clone.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
            clone.restype = ctypes.c_int
            with tempfile.TemporaryDirectory(prefix="chat-view-") as scratch:
                dest = Path(scratch).resolve() / "view.db"
                if clone(os.fsencode(path), os.fsencode(dest), 8):
                    raise Problem("snapshot_unavailable")
                if stamp(dest)[1] == before[1] or regular(dest).st_size != before[2]:
                    raise Problem("database_busy")
                con = sqlite3.connect(dest.as_uri() + "?mode=ro&immutable=1", uri=True)
                dest.unlink()
        elif hasattr(sqlite3.Connection, "deserialize") and before[2] <= 512 * 1024**2:
            # SQLite deserialize accepts a rollback-mode header. Only change
            # those two file format bytes on a private, closed in-memory copy.
            with path.open("rb") as f:
                image = bytearray(f.read(before[2] + 1))
            if len(image) != before[2] or image[:16] != b"SQLite format 3\0":
                raise Problem("database_busy")
            image[18:20] = b"\x01\x01"
            con = sqlite3.connect(":memory:")
            con.deserialize(image)
        else:
            raise Problem("snapshot_unavailable")
        if auxiliary(path) or stamp(path) != before:
            raise Problem("database_busy")
        return con
    except BaseException:
        if con is not None:
            con.close()
        raise


@contextlib.contextmanager
def connection(path):
    regular(path)
    with path.open("rb") as file:
        head = file.read(20)
    if len(head) != 20 or not head.startswith(b"SQLite format 3\0"):
        raise Problem("database_invalid")
    if not auxiliary(path) and head[18:20] == b"\x02\x02":
        con = quiet_view(path)
    else:
        con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA temp_store=MEMORY")
        con.execute("BEGIN")
        yield con
    finally:
        con.close()


def columns(con, table):
    check = con.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not check or not check[0].upper().startswith("CREATE TABLE"):
        raise Problem("database_schema")
    return {row[1] for row in con.execute("PRAGMA table_info(" + table + ")")}


def catalog(home: Path):
    path = latest(home, "state")
    if path is None:
        return {}
    with connection(path) as con:
        keys = columns(con, "threads")
        # Never fetch the title, directory, first user prompt or account fields.
        params = [
            key
            for key in (
                "id",
                "source",
                "thread_source",
                "agent_role",
                "agent_path",
                "agent_nickname",
                "rollout_path",
                "history_mode",
                "archived",
            )
            if key in keys
        ]
        if "id" not in params:
            raise Problem("database_schema")
        rows = {}
        # The database can remove optional columns but cannot supply identifiers.
        for fields in con.execute("SELECT " + ",".join(params) + " FROM threads"):  # noqa: S608
            row = dict(zip(params, fields))
            key = row["id"]
            if isinstance(key, str) and UUID.fullmatch(key):
                if key.lower() in rows:
                    raise Problem("duplicate_identity")
                rows[key.lower()] = row
        return rows


class History:
    def __init__(self, con):
        self.con = con
        needed = {
            "thread_id",
            "rollout_ordinal",
            "created_at_ms",
            "item_type",
            "item_json",
        }
        if not needed <= columns(con, "thread_items"):
            raise Problem("database_schema")
        try:
            self.fields = columns(con, "thread_history_projection_state")
        except Problem:
            self.fields = set()

    def progress(self, key):
        fields = [
            "next_rollout_byte_offset",
            "items_revision_byte_offset",
            "next_rollout_ordinal",
        ]
        if "thread_id" not in self.fields or fields[0] not in self.fields:
            return None
        selected = [name if name in self.fields else "NULL" for name in fields]
        rows = self.con.execute(
            "SELECT "  # noqa: S608 - identifiers come only from the fixed list above
            + ",".join(selected)
            + " FROM thread_history_projection_state WHERE thread_id=?",
            (key,),
        ).fetchmany(2)
        if len(rows) != 1:
            return None
        size, revision, end = rows[0]
        if (
            type(size) is not int
            or size <= 0
            or (fields[1] in self.fields and (type(revision) is not int or revision != size))
            or (fields[2] in self.fields and (type(end) is not int or end <= 0))
        ):
            return None
        return size, end

    def segment_matches(self, key, first, end, size):
        """A continuation needs a complete database view of this physical piece."""
        if (
            "items_revision_byte_offset" not in self.fields
            or self.progress(key) != (size, end)
        ):
            return False
        invalid = self.con.execute(
            "SELECT 1 FROM thread_items WHERE thread_id=? AND "
            "(typeof(rollout_ordinal)!='integer' OR rollout_ordinal<? OR rollout_ordinal>=?) "
            "LIMIT 1",
            (key, first, end),
        ).fetchone()
        return invalid is None

    def messages(self, key, *, stop=None):
        output = []
        total = 0
        for raw, ts, ordinal in self.con.execute(
            """
            SELECT item_json,created_at_ms,rollout_ordinal FROM thread_items
            WHERE thread_id=? AND item_type IN
              ('userMessage','agentMessage','UserMessage','AgentMessage','plan','Plan')
            ORDER BY rollout_ordinal""",
            (key,),
        ):
            if stop is not None and ordinal >= stop:
                break
            msg = message(visible(json.loads(raw)), ts)
            if msg:
                total += len(msg.text)
                if total > MAX_CHAT:
                    raise Problem("too_large")
                output.append(msg)
        return output
