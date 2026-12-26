"""Explicit repair uses synthetic profiles and never relaxes ordinary save."""

import json
import os
from dataclasses import replace
from unittest import mock

from support import A, B, C, Case, T, meta, pair

from chatarchive.collect import Chat, Scan
from chatarchive.events import Message, alias
from chatarchive.safeio import Problem, atomic, locked
from chatarchive.storage import audit, parse, repair, save, verify


class Audit(Case):
    def setUp(self):
        super().setUp()
        self.path.write_bytes(meta() + pair() + pair("结尾", "好的", T + 10))
        self.backups = self.store / "Backups"

    def snapshot(self):
        return {
            path: (
                path.stat().st_mtime_ns,
                path.read_bytes() if path.is_file() else None,
            )
            for path in self.out.rglob("*")
        }

    def audit(self, result):
        return audit(result, self.out, self.home)

    def repair(self, result):
        return repair(result, self.out, self.home)

    def test_missing_archive_and_noop_are_read_only(self):
        result = self.read()
        report = self.audit(result)
        self.assertEqual((report["new"], report["missing_messages"]), (1, 4))
        self.assertEqual(report["created"], 0)
        self.assertFalse(self.out.exists())
        saved = self.repair(result)
        self.assertEqual((saved["created"], saved["backups"]), (1, 0))
        previous = self.snapshot()
        report = self.audit(result)
        self.assertEqual(report["matched"], 1)
        self.assertEqual(report, self.repair(result))
        self.assertEqual(self.snapshot(), previous)

    def test_gaps_duplicates_and_new_pages(self):
        self.run_save()
        old_page, old_index = self.file.read_bytes(), self.idx.read_bytes()
        before = self.snapshot()
        result = self.read()
        messages = result.chats[0].messages
        messages.insert(1, messages[0])
        messages.insert(0, Message("user", "开头", T - 1))
        messages.append(Message("assistant", "还有一条", T + 12))
        result.chats.append(Chat(alias(B), messages[:2]))
        report = self.audit(result)
        self.assertEqual(
            (report["new"], report["repairable"], report["missing_messages"]),
            (1, 1, 5),
        )
        with self.assertRaisesRegex(Problem, "source_changed"):
            save(result, self.out, self.home)
        self.assertEqual(self.snapshot(), before)
        stats = self.repair(result)
        self.assertEqual(
            (stats["created"], stats["updated"], stats["backups"]), (1, 1, 2)
        )
        self.assertEqual(verify(self.out), (2, 9))
        self.assertEqual(parse(self.file.read_bytes(), alias(A)), result.chats[0])
        (batch,) = self.backups.iterdir()
        copy = batch / "Chats" / self.file.name
        self.assertEqual(copy.read_bytes(), old_page)
        self.assertEqual((batch / "Index.md").read_bytes(), old_index)
        if os.name != "nt":
            for item in (batch, copy, batch / "Index.md"):
                self.assertEqual(item.stat().st_mode & 0o077, 0)
        messages.append(Message("user", "再补一条", T + 13))
        self.assertEqual(self.repair(result)["backups"], 2)
        self.assertEqual(len(list(self.backups.iterdir())), 2)
        self.assertEqual(copy.read_bytes(), old_page)
        self.assertEqual((batch / "Index.md").read_bytes(), old_index)
        self.assertEqual(self.audit(result)["matched"], 2)

    def test_conflicts_refuse_entire_batch(self):
        self.run_save()
        before = self.snapshot()
        current = self.read().chats[0]
        first, *others = current.messages
        for changed in (
            others,
            [others[0], first, *others[1:]],
            [replace(first, text="改写"), *others],
            [replace(first, role="assistant"), *others],
            [replace(first, ts=T + 1), *others],
        ):
            result = Scan([Chat(alias(B), [first]), Chat(alias(A), changed)])
            report = self.audit(result)
            self.assertEqual((report["new"], report["conflicts"]), (1, 1))
            with self.assertRaisesRegex(Problem, "source_changed"):
                self.repair(result)
            self.assertEqual(self.snapshot(), before)

    def test_duplicate_count_cannot_shrink(self):
        msg = Message("user", "同一句", T)
        self.repair(Scan([Chat(alias(A), [msg, msg])]))
        new = Scan([Chat(alias(A), [msg, replace(msg, ts=T + 1)])])
        self.assertEqual(self.audit(new)["conflicts"], 1)
        with self.assertRaisesRegex(Problem, "source_changed"):
            self.repair(new)

    def test_incomplete_sources_never_repair(self):
        for issue in ("database_only", "compressed_database_only", "partial"):
            result = self.read()
            if issue == "partial":
                result.issues[alias(B)] = issue
            else:
                result.stats[issue] = 1
            self.assertEqual(self.audit(result)["new"], 1)
            with self.assertRaisesRegex(Problem, "incomplete_source"):
                self.repair(result)
            self.assertFalse(self.out.exists())

    def test_excluded_and_missing_pages_stay_untouched(self):
        other = self.logs / (B + ".jsonl")
        other.write_bytes(meta(B) + pair("另一个问题", "另一份回答"))
        self.run_save()
        previous = self.snapshot()
        self.path.write_bytes(
            self.path.read_bytes() + pair("这次不要保存", "好的", T + 20)
        )
        self.assertEqual(self.repair(self.read(exclude=[B]))["retained"], 2)
        self.assertEqual(self.snapshot(), previous)
        other.unlink()
        self.assertEqual(self.audit(self.read())["retained"], 2)
        self.assertEqual(self.snapshot(), previous)
        (self.logs / (C + ".jsonl")).write_bytes(meta(C) + pair())
        result = self.read(only=[C])
        self.assertEqual(self.repair(result)["backups"], 1)
        self.assertEqual(self.file.read_bytes(), previous[self.file][1])
        self.assertEqual(verify(self.out), (3, 8))

    def test_parent_cut_is_semantic(self):
        parent = self.read().chats[0]
        tail = Chat(alias(B), [Message("user", "接着说", T + 20)], False, parent.code, 2)
        sibling = replace(tail, code=alias(C))
        with self.assertRaisesRegex(Problem, "source_changed"):
            self.repair(Scan([parent, tail, sibling]))
        self.assertFalse(self.out.exists())
        self.repair(Scan([parent, tail]))
        before = self.snapshot()
        new = Message("assistant", "补充", T + 2)
        for pages in (
            [parent, replace(tail, keep=1)],
            [parent, replace(tail, parent=alias(C))],
            [parent, sibling],
            [replace(parent, messages=[new, *parent.messages]), tail],
            [replace(parent, messages=[new, *parent.messages])],
        ):
            with self.assertRaisesRegex(Problem, "source_changed"):
                self.repair(Scan(pages))
            self.assertEqual(self.snapshot(), before)
        parent.messages.insert(2, new)
        self.assertEqual(self.repair(Scan([parent, tail]))["updated"], 1)
        self.assertEqual(verify(self.out), (2, 6))

    def test_edited_pages_and_index_block_every_write(self):
        self.run_save()
        result = self.read()
        result.chats.append(Chat(alias(B), result.chats[0].messages))
        for path in (self.file, self.idx):
            original = path.read_bytes()
            path.write_bytes(original + b"manual")
            before = self.snapshot()
            for op in (self.audit, self.repair):
                with self.assertRaisesRegex(Problem, "edited"):
                    op(result)
                self.assertEqual(self.snapshot(), before)
            path.write_bytes(original)

    def test_lock_backup_failure_and_concurrent_edit(self):
        self.run_save()
        self.path.write_bytes(self.path.read_bytes() + pair(time=T + 50))
        result = self.read()
        before = self.snapshot()
        with locked(self.store / ".lock"):
            with self.assertRaisesRegex(Problem, "busy"):
                self.repair(result)
        with mock.patch("chatarchive.storage.atomic", side_effect=OSError()):
            with self.assertRaises(OSError):
                self.repair(result)
        self.assertEqual(self.file.read_bytes(), before[self.file][1])
        self.assertEqual(self.idx.read_bytes(), before[self.idx][1])

        def edit_during_backup(path, data, previous=None):
            atomic(path, data, previous)
            if self.backups in path.parents and path.name == self.file.name:
                self.idx.write_bytes(b"manual edit")

        with mock.patch("chatarchive.storage.atomic", side_effect=edit_during_backup):
            with self.assertRaisesRegex(Problem, "edited"):
                self.repair(result)
        self.assertEqual(self.file.read_bytes(), before[self.file][1])
        self.assertEqual(self.idx.read_bytes(), b"manual edit")

    def test_linked_backup_directory_is_rejected(self):
        self.run_save()
        self.path.write_bytes(self.path.read_bytes() + pair(time=T + 50))
        try:
            self.backups.symlink_to(self.old, target_is_directory=True)
        except OSError:
            self.skipTest("links disallowed by this account")
        previous = self.file.read_bytes()
        with self.assertRaisesRegex(Problem, "link"):
            self.repair(self.read())
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertFalse(list(self.old.iterdir()))

    def test_index_disagreement_is_not_a_never_saved_page(self):
        self.run_save()
        self.file.unlink()
        before = self.snapshot()
        for operation in (self.audit, self.repair):
            with self.assertRaisesRegex(Problem, "index_changed"):
                operation(self.read())
        self.assertEqual(self.snapshot(), before)

    def test_cli_audit_repair_then_audit(self):
        self.run_save()
        self.path.write_bytes(
            meta() + pair() + pair("漏掉的问题", "补入", T + 5)
            + pair("结尾", "好的", T + 10)
        )
        args = ("--root", self.out, "--all", "--json")
        before = self.snapshot()
        output = self.cli("audit", *args, code=1)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(json.loads(output)["missing_messages"], 2)
        self.assertIn("no_selection", self.cli("repair", "--root", self.out, code=1))
        self.assertIn("source_changed", self.cli("save", *args, code=1))
        written = self.cli("repair", *args)
        self.assertEqual(json.loads(written)["backups"], 2)
        after = self.cli("audit", *args)
        self.assertEqual(json.loads(after)["matched"], 1)
        self.assertEqual(verify(self.out), (1, 6))
        for private in ("漏掉的问题", str(self.home), A, alias(A)):
            self.assertNotIn(private, output + written + after)
