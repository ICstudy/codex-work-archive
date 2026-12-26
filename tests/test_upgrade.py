"""End-to-end upgrades with synthetic logs and isolated output folders."""

import json
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

import archive
from support import A, B, Case, T, event, meta, pair

from chatarchive.events import alias
from chatarchive.storage import verify


class Upgrade(Case):
    def setUp(self):
        super().setUp()
        self.path.write_bytes(meta() + pair())
        self.flags = ("--root", self.out, "--json")

    def report(self, mode, *args, code=0):
        raw = self.cli(mode, *self.flags, *args, code=code)
        self.assertNotIn("换书会", raw)
        self.assertNotIn(str(self.place), raw)
        return json.loads(raw)

    def test_needs_explicit_selection(self):
        for mode in ("audit", "repair"):
            self.assertEqual(self.report(mode, code=1)["error"], "no_selection")
        self.assertFalse(self.out.exists())

    def test_read_only_then_fill_leading_gap_then_no_op(self):
        stats = self.report("audit", "--only", A, code=1)
        self.assertEqual((stats["new"], stats["missing_messages"]), (1, 2))
        self.assertFalse(self.out.exists())
        self.run_save()
        old = self.file.read_bytes()
        self.path.write_bytes(
            meta() + event("user_message", T - 1, message="先确认时间") + pair()
        )
        self.assertEqual(verify(self.out), (1, 2))
        self.assertEqual(self.report("save", "--all", code=1)["error"], "source_changed")
        stats = self.report("audit", "--only", alias(A), code=1)
        self.assertEqual((stats["repairable"], stats["missing_messages"]), (1, 1))
        self.assertEqual(self.file.read_bytes(), old)
        self.assertFalse((self.store / "Backups").exists())
        stats = self.report("repair", "--only", alias(A))
        self.assertEqual((stats["updated"], stats["backups"]), (1, 2))
        self.assertEqual(verify(self.out), (1, 3))
        self.assertEqual(self.report("audit", "--all")["matched"], 1)
        self.assertEqual(self.report("repair", "--all")["backups"], 0)

    def test_repair_stops_before_writing_on_source_error(self):
        (self.logs / (B + ".jsonl")).write_bytes(meta(B) + b"{")
        self.assertEqual(
            self.report("repair", "--all", code=1)["error"], "incomplete_source"
        )
        self.assertFalse(self.out.exists())
        self.assertEqual(self.report("repair", "--all", "--exclude", B)["created"], 1)
        self.assertEqual(verify(self.out), (1, 2))

    def test_exclusion_file_scopes_audit_and_repair(self):
        self.run_save()
        second = self.logs / (B + ".jsonl")
        second.write_bytes(meta(B) + pair("还书", "下周"))
        block = self.place / "exclude.txt"
        block.write_text(alias(A), encoding="utf-8")
        args = ("--all", "--exclude-file", block)
        stats = self.report("audit", *args, code=1)
        self.assertEqual((stats["retained"], stats["new"]), (1, 1))
        self.assertEqual(self.report("repair", *args)["created"], 1)
        self.assertEqual(self.report("audit", *args)["matched"], 1)
        self.assertEqual(verify(self.out), (2, 4))

    def test_watch_refreshes_unchanged_sources(self):
        args = archive.options().parse_args(
            ["watch", "--all", "--source", str(self.home), "--root", str(self.out), "--json"]
        )
        clock = iter([0, 1, 2, 86401, 86401])
        out = StringIO()
        with mock.patch("archive.time.monotonic", side_effect=lambda: next(clock)), \
                mock.patch("archive.time.sleep", side_effect=[None, None, KeyboardInterrupt]), \
                redirect_stdout(out), self.assertRaises(KeyboardInterrupt):
            archive.run(args)
        stats = [json.loads(line)["stats"] for line in out.getvalue().splitlines()]
        self.assertEqual([s.get("cache_hits", 0) for s in stats], [0, 1, 0])
