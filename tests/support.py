"""Only synthetic content. No test reads a workstation profile."""

import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from chatarchive.collect import scan
from chatarchive.events import alias
from chatarchive.storage import save

A, B, C, D = [str(uuid.UUID(int=i)) for i in range(1, 5)]
T = 1_760_000_000_000
APP = Path(__file__).resolve().parents[1] / "archive.py"


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode()


def row(kind, payload, time=T, ordinal=None):
    data = dict(timestamp=time, type=kind, payload=payload)
    if ordinal is not None:
        data["ordinal"] = ordinal
    return encode(data)


def meta(key=A, **props):
    return row("session_meta", {"id": key, **props})


def event(kind, time=T, **fields):
    return row("event_msg", dict(type=kind, **fields), time)


def pair(first="换书会要带什么？", answer="带一本旧书就可以参加。", time=T):
    return (
        event("task_started", time, turn_id=str(time))
        + event("user_message", time, message=first)
        + event("agent_message", time + 1, message=answer, phase="final_answer")
    )


def sql(path, cmd, params=()):
    with contextlib.closing(sqlite3.connect(path)) as db:
        with db:
            return db.execute(cmd, params).fetchall()


def item(role, text):
    if role == "user":
        return dict(type="userMessage", content=[dict(type="text", text=text)])
    return dict(type="agentMessage", text=text, phase="final_answer")


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.place = Path(temp.name).resolve()
        self.home = self.place / "虚构输入"
        self.logs = self.home / "sessions"
        self.logs.mkdir(parents=True)
        self.old = self.home / "archived_sessions"
        self.old.mkdir()
        self.path = self.logs / ("rollout-" + A + ".jsonl")
        self.out = self.place / "Local notes"
        self.store = self.out / "Chat-Archive" / "Codex-Work"
        self.file = self.store / "Chats" / (alias(A) + ".md")
        self.idx = self.store / "Index.md"

    def read(self, **kwargs):
        return scan(self.home, **kwargs)

    def run_save(self, **kwargs):
        result = self.read(**kwargs)
        self.assertFalse(result.issues)
        return save(result, self.out, self.home)

    def cli(self, *args, code=0, stdin=None):
        env = os.environ.copy()
        env.update(
            CODEX_HOME=str(self.home),
            HOME=str(self.place),
            USERPROFILE=str(self.place),
            PYTHONIOENCODING="utf-8",
            PYTHONDONTWRITEBYTECODE="1",
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(APP), *map(str, args)],
            cwd=self.place,
            env=env,
            input=stdin,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr
