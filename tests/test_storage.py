import json
import os
from unittest import mock

from support import A, B, Case, T, meta, pair

from chatarchive.events import alias
from chatarchive.safeio import Problem, atomic, locked, sha
from chatarchive.storage import verify


class Storage(Case):
    def setUp(self):
        super().setUp()
        self.path.write_bytes(meta() + pair())

    def test_repeated_capture_and_append(self):
        self.assertEqual(self.run_save()["created"], 1)
        before = self.file.stat().st_mtime_ns, self.idx.stat().st_mtime_ns
        self.assertEqual(verify(self.out), (1, 2))
        self.assertEqual(self.run_save()["unchanged"], 1)
        self.assertEqual(
            before, (self.file.stat().st_mtime_ns, self.idx.stat().st_mtime_ns)
        )
        self.path.write_bytes(
            self.path.read_bytes() + pair("再问一次", "补充答复", T + 5)
        )
        self.assertEqual(self.run_save()["updated"], 1)
        self.assertEqual(verify(self.out), (1, 4))
        self.assertNotIn("AI-Memory", [f.name for f in self.out.iterdir()])
        self.assertEqual(len(list(self.file.parent.glob("*.md"))), 1)
        self.assertIn("再问一次", self.file.read_text(encoding="utf-8"))

    def test_archive_move(self):
        self.run_save()
        self.path.rename(self.old / self.path.name)
        self.assertEqual(self.run_save()["updated"], 1)
        self.assertIn("已归档", self.file.read_text(encoding="utf-8"))

    def test_unavailable_source_preserves_old(self):
        self.run_save()
        before = self.file.read_bytes()
        self.path.unlink()
        self.assertEqual(self.run_save()["created"], 0)
        self.assertEqual(before, self.file.read_bytes())

    def test_manual_change_stops_write(self):
        self.run_save()
        self.file.write_bytes(self.file.read_bytes() + b"edited\n")
        self.path.write_bytes(meta() + pair() + pair(time=T + 12))
        with self.assertRaisesRegex(Problem, "edited"):
            self.run_save()
        self.assertTrue(self.file.read_bytes().endswith(b"edited\n"))
        with self.assertRaises(Problem):
            verify(self.out)

    def test_index_edit_is_preserved(self):
        self.run_save()
        self.idx.write_bytes(b"manual")
        with self.assertRaisesRegex(Problem, "edited"):
            self.run_save()
        self.assertEqual(self.idx.read_bytes(), b"manual")

    def test_shorter_or_divergent_source(self):
        self.path.write_bytes(meta() + pair() + pair("旧消息", "原文", T + 10))
        self.run_save()
        before = self.file.read_bytes()
        for raw in [meta() + pair(), meta() + pair("完全不同", "新的")]:
            self.path.write_bytes(raw)
            with self.assertRaisesRegex(Problem, "source_changed"):
                self.run_save()
            self.assertEqual(before, self.file.read_bytes())

    def test_mixed_selection_keeps_previous_index(self):
        (self.logs / (B + ".jsonl")).write_bytes(meta(B) + pair("别的对话", "内容"))
        self.run_save(only=[B])
        self.run_save(only=[A])
        self.assertEqual(verify(self.out), (2, 4))
        self.assertIn("别的对话", self.idx.read_text(encoding="utf-8"))

    def test_markdown_is_data(self):
        raw = "# 新标题\n\n## 2 · 用户\n\n<!-- sha256 fake -->\n\n~~~\n[可见文本]\n~~~"
        self.path.write_bytes(meta() + pair("测试换行和表格", raw))
        self.run_save()
        self.assertEqual(verify(self.out), (1, 2))
        self.assertIn("    ## 2 · 用户", self.file.read_text(encoding="utf-8"))

    def test_exclusive_creation_and_last_digest(self):
        p = self.place / "checked"
        atomic(p, b"one")
        with self.assertRaises(Problem):
            atomic(p, b"two")
        with self.assertRaises(Problem):
            atomic(p, b"three", sha(b"wrong"))
        self.assertEqual(p.read_bytes(), b"one")
        atomic(p, b"two", sha(b"one"))
        self.assertEqual(p.read_bytes(), b"two")

    def test_without_hard_links(self):
        with mock.patch("chatarchive.safeio.os.link", side_effect=OSError()):
            self.run_save()
        self.assertEqual(verify(self.out), (1, 2))

    def test_private_mode(self):
        if os.name == "nt":
            self.skipTest("POSIX modes")
        self.run_save()
        self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        self.assertEqual(self.file.parent.stat().st_mode & 0o077, 0)

    def test_symlink_and_output_inside_source(self):
        self.out.mkdir()
        try:
            (self.out / "Chat-Archive").symlink_to(self.place, target_is_directory=True)
        except OSError:
            self.skipTest("links disallowed by this account")
        with self.assertRaisesRegex(Problem, "link"):
            self.run_save()
        self.out = self.home / "new"
        with self.assertRaisesRegex(Problem, "source_overlap"):
            self.run_save()
        self.assertFalse(self.out.exists())

    def test_symlink_input(self):
        try:
            (self.logs / (B + ".jsonl")).symlink_to(self.path)
        except OSError:
            self.skipTest("links disallowed by this account")
        result = self.read()
        self.assertIn("link", result.issues.values())
        self.assertEqual(len(result.chats), 1)

    def test_git_and_memory_guard(self):
        self.out.mkdir()
        (self.out / ".git").mkdir()
        with self.assertRaisesRegex(Problem, "git_folder"):
            self.run_save()
        self.out = self.place / "ai-memory" / "Projects"
        with self.assertRaisesRegex(Problem, "private_root"):
            self.run_save()

    def test_lock(self):
        self.run_save()
        with locked(self.store / ".lock"):
            with self.assertRaisesRegex(Problem, "busy"):
                self.run_save()


class CommandLine(Case):
    def setUp(self):
        super().setUp()
        self.path.write_bytes(meta() + pair("从不应出现在日志的短语", "内容"))

    def test_scan_is_read_only(self):
        before = set(self.place.rglob("*"))
        result = self.cli("scan", "--json", "--titles")
        self.assertEqual(set(self.place.rglob("*")), before)
        self.assertEqual(json.loads(result)["pages"], 1)
        for hidden in ("短语", A, str(self.home), "内容"):
            self.assertNotIn(hidden, result)

    def test_save_verify_default_or_custom(self):
        self.cli("save", code=1)
        self.assertFalse(self.out.exists())
        self.cli("save", "--only", alias(A), "--root", self.out)
        self.assertTrue(self.file.exists())
        self.assertEqual(
            json.loads(self.cli("verify", "--root", self.out, "--json"))["verified"], 1
        )
        self.cli("save", "--all")
        self.assertTrue(
            (
                self.place / "AI-Local" / "Chat-Archive" / "Codex-Work" / "Index.md"
            ).is_file()
        )

    def test_invalid_root_message_has_no_private_path(self):
        text = self.cli(
            "save",
            "--all",
            "--source",
            self.home / "absent",
            "--root",
            self.out,
            "--json",
            code=1,
        )
        self.assertNotIn(str(self.place), text)
        self.assertFalse(self.out.exists())

    def test_interactive_menu(self):
        self.cli("menu", "--root", self.out, stdin="\n\n\n")
        self.assertFalse(self.out.exists())
        self.cli("menu", "--root", self.out, stdin="\n\n" + alias(A) + "\n")
        self.assertTrue(self.file.exists())

    def test_exclusion_file(self):
        path = self.place / "exclude"
        path.write_text("# Example\n" + A + "\n", encoding="utf-8-sig")
        self.cli("save", "--all", "--exclude-file", path)
        self.assertFalse(self.out.exists())
        path.write_text("mistyped", encoding="utf-8")
        self.assertIn(
            "invalid_selection",
            self.cli("save", "--all", "--exclude-file", path, code=1),
        )
        self.assertFalse(self.out.exists())

    def test_watch_safety(self):
        self.assertIn(
            "invalid_interval", self.cli("watch", "--all", "--interval", 0, code=1)
        )
        self.assertIn("no_selection", self.cli("watch", code=1))

    def test_watch_incremental_passes(self):
        from contextlib import redirect_stdout
        from io import StringIO

        import archive

        args = archive.options().parse_args(
            [
                "watch",
                "--all",
                "--source",
                str(self.home),
                "--root",
                str(self.out),
                "--json",
            ]
        )
        calls = []

        def tick(_):
            calls.append(1)
            if len(calls) == 1:
                self.path.write_bytes(
                    self.path.read_bytes() + pair("新消息", "已回复", T + 50)
                )
            if len(calls) == 3:
                raise KeyboardInterrupt

        with (
            mock.patch("archive.time.sleep", side_effect=tick),
            redirect_stdout(StringIO()) as output,
        ):
            with self.assertRaises(KeyboardInterrupt):
                archive.run(args)
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(
            [rows[0]["created"], rows[1]["updated"], rows[2]["unchanged"]], [1, 1, 1]
        )
        self.assertEqual(verify(self.out), (1, 4))
