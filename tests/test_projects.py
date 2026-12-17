from support import Case, meta, pair

from chatarchive.projects import filename, parse_project
from chatarchive.safeio import Problem


def project():
    return "\n".join(
        [
            "# 海报",
            "",
            "- 类别　项目交接",
            "- 记录日期　2026-05-06",
            "- 最近修订　2026-05-06",
            "- 发生或确认日期　未注明",
            "- 来源　模拟定稿反馈",
            "- 状态　项目记录",
            "- 字段行数　1,1,3,0,1",
            "",
            "## 目标与对象",
            "",
            "图书角的海报",
            "",
            "## 已选版本与保留项",
            "",
            "保留标题",
            "",
            "## 决定与原因",
            "",
            "无需预约",
            "",
            "## 模拟标题",
            "",
            "## 验证与缺口",
            "",
            "未记录",
            "",
            "## 下一步与例外",
            "",
            "活动限额时重新确认",
            "",
        ]
    )


class Projects(Case):
    def setUp(self):
        super().setUp()
        self.note = self.place / "review.md"
        self.note.write_bytes(project().encode())
        self.target = self.out / "AI-Memory" / "Projects" / "海报.md"

    def test_project_import(self):
        self.cli("project", self.note, "--root", self.out)
        self.assertFalse(self.target.exists())
        self.cli("project", self.note, "--reviewed", "--root", self.out)
        self.assertEqual(self.target.read_bytes(), self.note.read_bytes())
        self.assertFalse(self.store.exists())

    def test_existing_note_preserved(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"prior")
        self.assertIn(
            "exists",
            self.cli("project", self.note, "--root", self.out, "--reviewed", code=1),
        )
        self.assertEqual(self.target.read_bytes(), b"prior")

    def test_windows_names_and_separators(self):
        self.assertEqual(filename("LPT²"), "记录-LPT².md")
        self.assertEqual(filename("CON.txt"), "记录-CON.txt.md")
        self.assertEqual(filename("_template"), "记录-_template.md")
        self.assertEqual(filename("a/b"), "a-b.md")
        self.assertNotIn("/", filename("../../file"))
        self.assertEqual(filename("🌱" * 60), "🌱" * 50 + ".md")

    def test_windows_crlf(self):
        raw = project().replace("\n", "\r\n").encode("utf-8-sig")
        self.assertEqual(parse_project(raw), ("海报.md", project().encode()))

    def test_cannot_import_transcript(self):
        self.path.write_bytes(meta() + pair())
        self.run_save()
        self.assertIn(
            "project_format",
            self.cli("project", self.file, "--root", self.out, "--reviewed", code=1),
        )
        self.assertFalse(self.target.parent.exists())

    def test_wrong_schema_or_date(self):
        for before, after in [
            ("1,1,3,0,1", "1,1,4,0,1"),
            ("项目记录", "待确认"),
            ("2026-05-06", "2026-02-30"),
            ("项目交接", "已确认偏好"),
            ("模拟定稿反馈", ""),
            ("海报", "x" * 141),
        ]:
            with self.subTest(before=before):
                with self.assertRaises(Problem):
                    parse_project(project().replace(before, after).encode())

    def test_embeds_and_credentials_blocked(self):
        for v in [
            "<script>bad</script>",
            "密码：" + "imaginary",
            "https://example.invalid",
            "<img>",
        ]:
            with self.assertRaisesRegex(Problem, "review_private"):
                parse_project(project().replace("保留标题", v).encode())

    def test_size_limit(self):
        limit = 256 * 1024
        s = project().replace(
            "无需预约", "X" * (limit - len(project().replace("无需预约", "").encode()))
        )
        self.assertEqual(len(parse_project(s.encode())[1]), limit)
        with self.assertRaises(Problem):
            parse_project(s.replace("保留标题", "保留标题x").encode())


class Library(Case):
    def test_empty_library_and_no_merge(self):
        self.cli("init", "--root", self.out)
        dest = self.out / "AI-Memory"
        self.assertEqual(len(list(dest.rglob("*.md"))), 6)
        for name in ("Projects", "Cases", "Preferences", "Context", "Methods"):
            self.assertTrue((dest / name / "_template.md").is_file())
        self.assertFalse(self.store.exists())
        original = dest / "Start.md"
        original.write_bytes(b"personal")
        self.assertIn("library_exists", self.cli("init", "--root", self.out, code=1))
        self.assertEqual(original.read_bytes(), b"personal")

    def test_private_templates_are_not_copied(self):
        from unittest import mock

        from chatarchive.projects import initialize

        with mock.patch("chatarchive.projects.read", return_value=b"modified"):
            with self.assertRaisesRegex(Problem, "template_changed"):
                initialize(self.out)
        self.assertFalse(self.out.exists())
