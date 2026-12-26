import gzip
import json
from unittest import mock

from support import A, B, C, Case, T, event, item, meta, pair, row

from chatarchive.events import alias
from chatarchive.privacy import MASK, scrub
from chatarchive.safeio import Problem


class Inputs(Case):
    def test_legacy_with_internal_mirrors(self):
        def raw(role, text):
            return row(
                "response_item",
                dict(
                    type="message",
                    role=role,
                    content=[dict(type="input_text", text=text)],
                ),
            )

        self.path.write_bytes(
            meta(cwd="hidden-directory", base_instructions="hidden-prompt")
            + event("task_started")
            + raw("system", "hidden-system")
            + raw("developer", "hidden-dev")
            + raw("user", "# AGENTS.md instructions\nhidden-configuration")
            + raw("user", "保留标题")
            + row("response_item", dict(type="reasoning", summary="hidden-reason"))
            + row(
                "response_item", dict(type="function_call_output", output="hidden-tool")
            )
            + event("user_message", message="保留标题")
            + event("agent_message", recipient="tool", message="hidden-call")
            + event("agent_message", phase="commentary", message="hidden-progress")
            + raw("assistant", "明白")
            + event("agent_message", message="明白")
        )
        self.run_save()
        text = self.file.read_text(encoding="utf-8")
        self.assertNotIn("hidden-", text)
        self.assertNotIn(A, text)
        for v in ("保留标题", "明白"):
            self.assertEqual(text.count(v), 1)

    def test_completed_messages(self):
        first = {**item("user", "新问题"), "id": "u"}
        first["content"].append(dict(type="local_image", path="ignored"))
        answer = {**item("assistant", "新回答"), "id": "a"}
        self.path.write_bytes(
            meta()
            + pair()
            + b"".join(event("item_completed", item=i) for i in [first, answer, answer])
        )
        result = self.read()
        msgs = result.chats[0].messages
        self.assertEqual(len(msgs), 2)
        self.assertIn("附件 × 1", msgs[0].text)
        self.assertNotIn("ignored", msgs[0].text)
        self.assertEqual(msgs[-1].text, "新回答")

    def test_repeated_completion_id_cannot_hide_an_optout(self):
        initial = dict(item("user", "报名"), id="u")
        revision = dict(item("user", "本次不归档"), id="u")
        self.path.write_bytes(
            meta()
            + event("item_completed", turn_id="t", item=initial)
            + event("item_completed", turn_id="t", item=revision)
        )
        result = self.read()
        self.assertFalse(result.chats)
        self.assertEqual(result.stats["excluded"], 1)

    def test_repeated_completion_id_with_conflicting_text(self):
        initial = dict(item("user", "报名"), id="u")
        revision = dict(item("user", "取消报名"), id="u")
        self.path.write_bytes(
            meta()
            + event("item_completed", turn_id="t", item=initial)
            + event("item_completed", turn_id="t", item=revision)
        )
        result = self.read()
        self.assertFalse(result.chats)
        self.assertTrue(result.issues)

    def test_only_response_items(self):
        self.path.write_bytes(
            meta()
            + row(
                "response_item",
                dict(
                    type="message",
                    role="user",
                    content=[dict(type="input_text", text="旧格式")],
                ),
            )
            + row(
                "response_item",
                dict(
                    type="message",
                    role="assistant",
                    recipient="tool",
                    content=[dict(type="output_text", text="IGNORE")],
                ),
            )
            + row(
                "response_item",
                dict(
                    type="message",
                    role="assistant",
                    phase="final_answer",
                    content=[dict(type="output_text", text="答案")],
                ),
            )
        )
        self.assertEqual(
            [m.text for m in self.read().chats[0].messages], ["旧格式", "答案"]
        )

    def test_opt_out(self):
        for request in [
            "这次不要保存",
            "本次不存档。",
            "请不要记录",
            "下面我说件事，请勿保存。",
            "不要把这段聊天写入库",
            "Don't save this",
            "Please do not store this conversation",
            "本轮不归档",
            "这次别记",
            "只看，不要记",
            "这次不要写进笔记",
            "本次不要記錄",
            "请不要把这条消息存入记忆库",
            "Never retain this exchange",
            "这段对话不要归档",
        ]:
            with self.subTest(request=request):
                self.path.write_bytes(meta() + pair() + pair(request, "无关"))
                self.assertEqual(self.run_save()["created"], 0)
                self.assertFalse(self.out.exists())

    def test_opt_out_later(self):
        self.path.write_bytes(meta() + pair())
        self.run_save()
        prev = self.file.read_bytes()
        self.path.write_bytes(self.path.read_bytes() + pair("不保存", "不再收录"))
        self.assertFalse(self.read().chats)
        self.assertEqual(self.file.read_bytes(), prev)

    def test_only_main(self):
        for props in [
            dict(source={"subagent": {}}),
            dict(source="sub_agent"),
            dict(thread_source="guardian_review"),
            dict(agent_path="team/child"),
            dict(thread_source="automation"),
            dict(thread_source="system"),
            dict(agent_role="worker"),
        ]:
            self.path.write_bytes(meta(**props) + pair())
            self.assertFalse(self.read().chats)
        self.path.write_bytes(meta() + event("agent_message", message="仅助手"))
        self.assertFalse(self.read().chats)

    def test_rollback(self):
        self.path.write_bytes(
            meta()
            + pair()
            + pair("待撤回", "撤回")
            + event("thread_rolled_back", num_turns=1)
        )
        self.assertEqual(len(self.read().chats[0].messages), 2)

    def test_repeated_message_is_real(self):
        self.path.write_bytes(meta() + pair() + pair(time=T + 500))
        self.assertEqual(len(self.read().chats[0].messages), 4)

    def test_credential_and_path_redaction(self):
        word = "UnpublishedExample"
        private_path = "/" + "/".join(["Users", word, "draft"])
        fake_host = ".".join(["192", "0", "2", "8"])
        fake_drive = chr(81) + ":\\" + word + "\\file"
        samples = [
            "Bearer " + word,
            "API_KEY=" + word,
            "密码：" + word,
            "token: " + word,
            "Cookie: flag=" + word + "; v=" + word,
            "!" + "[image](https://" + word + ".invalid)",
            "https://service.invalid/?code=" + word,
            word + "@example.invalid",
            private_path,
            fake_drive,
            "-----BEGIN " + "PRIVATE KEY-----\n" + word,
            "sk-" + word + word,
            "gh" + "p_" + word,
        ]
        for raw in samples:
            with self.subTest(kind=raw[:5]):
                self.assertNotIn(word, scrub(raw))
        self.assertNotIn(fake_host, scrub(fake_host))
        self.assertNotIn(B, scrub(B))

    def test_credential_reply(self):
        raw = (
            "<send_user_message_question_reply>"
            + json.dumps([{"question": "请输入密码", "answer": "synthetic words only"}])
            + "</send_user_message_question_reply>"
        )
        self.path.write_bytes(meta() + pair(raw, "收到"))
        self.run_save()
        data = self.file.read_text(encoding="utf-8")
        self.assertIn(MASK, data)
        self.assertNotIn("synthetic words", data)

    def test_archived_gzip(self):
        path = self.old / (A + ".jsonl.gz")
        path.write_bytes(gzip.compress(meta() + pair()))
        self.assertTrue(self.read().chats[0].archived)

    def test_zstd(self):
        try:
            from compression import zstd
        except ImportError:
            try:
                import zstandard as zstd
            except ImportError:
                self.skipTest("optional zstd decoder")
        path = self.logs / (A + ".jsonl.zst")
        with zstd.open(path, "wb") as stream:
            stream.write(meta() + pair())
        self.assertEqual(len(self.read().chats[0].messages), 2)

    def test_wrong_header_and_partial(self):
        for data in [
            meta(B) + pair(),
            meta() + pair() + b"{",
            meta() + pair() + meta(),
            b"not-json\n",
        ]:
            self.path.write_bytes(data)
            result = self.read()
            self.assertFalse(result.chats)
            self.assertTrue(result.issues)

    def test_only_and_exclude(self):
        self.path.write_bytes(meta() + pair())
        (self.logs / (B + ".jsonl")).write_bytes(meta(B) + pair())
        self.assertEqual([c.code for c in self.read(only=[A]).chats], [alias(A)])
        self.assertEqual(
            [c.code for c in self.read(exclude=[alias(A)]).chats], [alias(B)]
        )
        with self.assertRaises(Problem):
            self.read(exclude=["Bad id"])

    def test_copies_must_share_prefix(self):
        self.path.write_bytes(meta() + pair())
        other = self.old / self.path.name
        other.write_bytes(meta() + pair() + pair(time=T + 10))
        self.assertEqual(len(self.read().chats[0].messages), 4)
        other.write_bytes(meta() + pair("另一条", "冲突"))
        self.assertIn("conflicting_copies", self.read().issues.values())

    def test_windows_segments(self):
        self.path.write_bytes(meta() + pair())
        segment = self.logs / (A + "_" + B + ".jsonl")
        segment.write_bytes(meta() + pair() + pair("追加", "第二轮", T + 5))
        self.assertEqual(len(self.read().chats[0].messages), 4)
        self.assertFalse(self.read(exclude=[B]).chats)
        segment.write_bytes(meta() + pair("这次不要保存", "放弃", T + 5))
        self.assertFalse(self.read().chats)
        segment.write_bytes(meta(C) + pair())
        self.assertTrue(self.read().issues)

    def test_implicit_metadata_not_exported(self):
        self.path.write_bytes(
            meta()
            + pair("附件信息", "核对<oai-mem-citation>ignored</oai-mem-citation>")
        )
        self.assertEqual(self.read().chats[0].messages[-1].text, "核对")

    def test_incomplete_view_is_rejected(self):
        self.path.write_bytes(meta() + pair())
        with mock.patch(
            "chatarchive.collect.stamp",
            side_effect=[(0, 1, 40, 3, 0), (0, 1, 45, 4, 0)],
        ):
            self.assertTrue(self.read().issues)
