import contextlib
import json
import sqlite3
import sys
from unittest import mock

from support import A, B, Case, T, item, pair, row, sql

from chatarchive.events import alias
from chatarchive.history import connection
from chatarchive.storage import verify


class HistoryFixture(Case):
    def setUp(self):
        super().setUp()
        self.state = self.home / "state_1.sqlite"
        self.history = self.home / "thread_history_2.sqlite"
        self.segment = self.logs / (A + "_" + B + ".jsonl")
        self.base = dict(
            id=A,
            session_id=A,
            source="vscode",
            history_mode="paginated",
            thread_source="user",
        )
        sql(
            self.state,
            "create table threads(id,source,thread_source,history_mode,rollout_path,archived)",
        )
        sql(
            self.state,
            "insert into threads values (?,?,?,?,?,?)",
            (A, "vscode", "user", "paginated", str(self.path), 0),
        )
        sql(
            self.history,
            "create table thread_items(thread_id,rollout_ordinal,item_type,item_json,created_at_ms)",
        )
        sql(
            self.history,
            "create table thread_history_projection_state(thread_id,next_rollout_byte_offset,items_revision_byte_offset,next_rollout_ordinal)",
        )
        self.before = [
            ("user", "先看第一版"),
            ("assistant", "已展示"),
            ("user", "原有旧尾"),
        ]
        self.after = [("user", "保留标题"), ("assistant", "只调整版式")]
        self.cut = self.write(A, self.path, 0, self.base, self.before, T)

    def write(self, key, path, start, info, messages, begin):
        raw = row("session_meta", info, begin, start)
        sql(self.history, "delete from thread_items where thread_id=?", (key,))
        for i, (role, text) in enumerate(messages, 1):
            raw += row(
                "event_msg",
                dict(
                    type="user_message" if role == "user" else "agent_message",
                    message=text,
                ),
                begin + i,
                start + i,
            )
            obj = item(role, text)
            sql(
                self.history,
                "insert into thread_items values (?,?,?,?,?)",
                (key, start + i, obj["type"], json.dumps(obj), begin + i),
            )
        sql(
            self.history,
            "delete from thread_history_projection_state where thread_id=?",
            (key,),
        )
        sql(
            self.history,
            "insert into thread_history_projection_state values (?,?,?,?)",
            (key, len(raw), len(raw), start + len(messages) + 1),
        )
        path.write_bytes(raw)
        return sum(len(line) for line in raw.splitlines(keepends=True)[:3])

    def link(self, offset=0, first=3, after=None):
        info = dict(
            self.base,
            history_base=dict(
                thread_id=A, end_ordinal_exclusive=3, end_byte_offset=self.cut + offset
            ),
        )
        self.write(B, self.segment, first, info, after or self.after, T + 10)
        sql(self.state, "update threads set rollout_path=?", (str(self.segment),))


class HistoryTests(HistoryFixture):
    def test_registered_and_complete(self):
        result = self.read()
        self.assertEqual(len(result.chats[0].messages), 3)
        self.assertEqual(result.stats["sqlite"], 1)
        self.assertEqual(result.issues, {})

    def test_stale_database_uses_log(self):
        self.path.write_bytes(
            self.path.read_bytes() + pair("日志更新", "后续", T + 200)
        )
        result = self.read()
        self.assertEqual(result.stats["log"], 1)
        self.assertEqual(len(result.chats[0].messages), 5)

    def test_projection_without_log(self):
        self.path.unlink()
        self.assertEqual(self.read().stats["database_only"], 1)
        sql(
            self.history,
            "update thread_history_projection_state set items_revision_byte_offset=0",
        )
        self.assertTrue(self.read().issues)

    def test_missing_decoder_never_substitutes_a_projection(self):
        self.path.rename(self.path.with_suffix(".jsonl.zst"))
        # Exercise the real import path on interpreters with either decoder.
        with mock.patch.dict(sys.modules, {"compression": None, "zstandard": None}):
            result = self.read()
            self.assertIn("zstd_unavailable", result.issues.values())
            self.assertFalse(result.chats)
            self.history.unlink()
            result = self.read()
            self.assertIn("zstd_unavailable", result.issues.values())
            self.assertFalse(result.chats)

    def test_sqlite_is_readonly(self):
        before = {p.name: p.read_bytes() for p in self.home.glob("*.sqlite*")}
        with connection(self.history) as db:
            with self.assertRaises(sqlite3.Error):
                db.execute("delete from thread_items")
        self.run_save()
        self.assertEqual(
            before, {p.name: p.read_bytes() for p in self.home.glob("*.sqlite*")}
        )

    def test_wal_active(self):
        # The visible log agrees with the WAL commit, not the uncommitted row.
        messages = [("user", "已提交的新值"), *self.before[1:]]
        self.write(A, self.path, 0, self.base, messages, T)
        sql(
            self.history,
            "update thread_items set item_json=? where rollout_ordinal=1",
            (json.dumps(item(*self.before[0])),),
        )
        with contextlib.closing(sqlite3.connect(self.history)) as writer:
            writer.execute("pragma journal_mode=wal").fetchone()
            writer.execute(
                "update thread_items set item_json=? where rollout_ordinal=1",
                (json.dumps(item("user", "已提交的新值")),),
            )
            writer.commit()
            writer.execute(
                "update thread_items set item_json=? where rollout_ordinal=1",
                (json.dumps(item("user", "未提交")),),
            )
            self.assertEqual(self.read().chats[0].messages[0].text, "已提交的新值")
            writer.rollback()

    def test_wal_idle(self):
        sql(self.history, "pragma journal_mode=wal")
        before = {p.name: p.read_bytes() for p in self.home.glob("*.sqlite*")}
        result = self.read()
        if sys.platform == "darwin" or hasattr(sqlite3.Connection, "deserialize"):
            self.assertEqual(result.stats["sqlite"], 1)
        else:
            self.assertEqual(result.stats["log"], 1)
        self.assertEqual(
            before, {p.name: p.read_bytes() for p in self.home.glob("*.sqlite*")}
        )

    def test_historical_prefix_and_continuation(self):
        self.run_save()
        before = self.file.read_bytes()
        self.link()
        result = self.read()
        self.assertEqual(result.issues, {})
        self.assertEqual(len(result.chats), 2)
        self.assertEqual(result.chats[1].parent, alias(A))
        self.assertEqual(result.chats[1].keep, 2)
        self.assertEqual(self.run_save()["created"], 1)
        self.assertEqual(verify(self.out), (2, 5))
        self.assertEqual(self.file.read_bytes(), before)
        text = (self.file.parent / (alias(B) + ".md")).read_text(encoding="utf-8")
        self.assertIn("前 2 条", text)
        self.assertNotIn("原有旧尾", text)
        self.assertIn("只调整版式", text)
        self.assertEqual(self.run_save()["unchanged"], 2)

    def test_exclude_both(self):
        self.link()
        for key in (A, B):
            self.assertFalse(self.read(exclude=[key]).chats)
        self.link(after=[("user", "本轮不保存")])
        self.assertFalse(self.read().chats)

    def test_new_record_isolated_from_fork(self):
        info = dict(
            self.base,
            forked_from_id=B,
            history_base=dict(thread_id=B, end_ordinal_exclusive=3, end_byte_offset=10),
        )
        self.write(A, self.path, 3, info, self.after, T + 10)
        result = self.read()
        self.assertFalse(result.issues)
        self.assertEqual(result.chats[0].parent, "")

    def test_bad_cut_and_ordinal(self):
        self.link(offset=-1)
        self.assertIn("boundary", self.read().issues.values())
        self.link(first=4)
        self.assertIn("ordinal", self.read().issues.values())

    def test_database_partial_conflict(self):
        self.link()
        sql(
            self.history,
            "update thread_history_projection_state set items_revision_byte_offset=0 where thread_id=?",
            (B,),
        )
        self.assertFalse(self.read().chats)
        self.assertIn("split_mismatch", self.read().issues.values())

    def test_cannot_substitute_another_database_row(self):
        self.link()
        sql(
            self.history,
            "update thread_items set created_at_ms=created_at_ms+1 where thread_id=?",
            (B,),
        )
        self.assertFalse(self.read().chats)
        self.assertIn("split_mismatch", self.read().issues.values())

    def test_registration_removed(self):
        self.link()
        sql(self.state, "delete from threads")
        self.assertTrue(self.read().issues)
        self.assertFalse(self.read().chats)

    def test_unavailable_segment(self):
        self.link()
        self.segment.unlink()
        self.assertFalse(self.read().chats)
        self.assertIn("missing_segment", self.read().issues.values())

    def test_catalog_can_exclude_agent(self):
        sql(self.state, "update threads set thread_source='subagent'")
        self.assertFalse(self.read().chats)

    def test_compressed_optout_wins_over_stale_database(self):
        import gzip

        path = self.path.with_suffix(".jsonl.gz")
        path.write_bytes(
            gzip.compress(self.path.read_bytes() + pair("请不要保存", "跳过", T + 50))
        )
        self.path.unlink()
        result = self.read()
        self.assertFalse(result.chats)
        self.assertEqual(result.stats["excluded"], 1)
