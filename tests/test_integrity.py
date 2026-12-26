"""Synthetic projections, compressed continuations, and consecutive watch scans."""

import gzip
import json
import os
import unittest
from unittest import mock

from support import A, B, C, T, encode, item, pair, row, sql
from test_history import HistoryFixture

from chatarchive.events import alias
from chatarchive.safeio import stamp
from chatarchive.storage import verify


def zstd(data):
    try:
        from compression import zstd as codec
    except ImportError:
        try:
            import zstandard
        except ImportError:
            raise unittest.SkipTest("optional zstd decoder") from None
        return zstandard.ZstdCompressor(write_checksum=True).compress(data)
    return codec.compress(data, options={codec.CompressionParameter.checksum_flag: 1})


def compress(path, suffix=".gz"):
    target = path.with_name(path.name + suffix)
    encode = gzip.compress if suffix == ".gz" else zstd
    target.write_bytes(encode(path.read_bytes()))
    path.unlink()
    return target


class IntegrityTests(HistoryFixture):
    def assert_blocked(self, result):
        self.assertFalse(result.chats)
        self.assertTrue(result.issues)
        self.assertNotIn("unexpected_error", result.issues.values())

    def assert_excluded(self, result):
        self.assertFalse(result.chats)
        self.assertFalse(result.issues)
        self.assertEqual(result.stats["excluded"], 1)

    def omit(self, position, key=A):
        # Leave both byte offsets and the next ordinal untouched.
        sql(
            self.history,
            "delete from thread_items where thread_id=? and rollout_ordinal=?",
            (key, position),
        )

    def assert_complete(self, result):
        self.assertFalse(result.issues)
        self.assertEqual(len(result.chats), 1)
        self.assertEqual(
            [(m.role, m.text, m.ts) for m in result.chats[0].messages],
            [(r, t, T + n) for n, (r, t) in enumerate(self.before, 1)],
        )

    def test_full_progress_does_not_prove_all_messages_are_present(self):
        for position in (1, 2, 3):
            with self.subTest(position=position):
                self.write(A, self.path, 0, self.base, self.before, T)
                self.omit(position)
                self.assert_complete(self.read())
                packed = compress(self.path)
                self.assert_complete(self.read())
                packed.unlink()

    def test_database_matches_longer_copy_in_archived_directory(self):
        self.path.rename(self.old / self.path.name)
        raw = (self.old / self.path.name).read_bytes()
        self.path.write_bytes(raw[: self.cut])
        self.assert_complete(self.read())
        compress(self.path)
        self.assert_complete(self.read())

    def test_database_alone_cannot_certify_or_repair(self):
        self.path.unlink()
        args = ("--root", self.out, "--all", "--json")
        report = json.loads(self.cli("audit", *args, code=1))
        self.assertEqual(report["stats"]["database_only"], 1)
        self.assertEqual(
            json.loads(self.cli("repair", *args, code=1))["error"], "incomplete_source"
        )
        self.assertFalse(self.out.exists())

    def test_split_rejects_invalid_database_ordinals(self):
        self.link()
        for invalid in (None, 2, 3.5, 6):
            with self.subTest(invalid=invalid):
                sql(
                    self.history,
                    "update thread_items set rollout_ordinal=? "
                    "where thread_id=? and item_type=?",
                    (invalid, B, "userMessage"),
                )
                self.assert_blocked(self.read())

    def test_repeated_submit_survives_middle_gap(self):
        self.before = [("user", "again")] * 3
        self.write(A, self.path, 0, self.base, self.before, T)
        self.omit(2)
        self.assert_complete(self.read())
        self.assertEqual(self.run_save()["created"], 1)
        self.assertEqual(self.run_save()["unchanged"], 1)
        self.assertEqual(verify(self.out), (1, 3))

    def test_zstd_projection_gap_then_optout(self):
        self.omit(2)
        packed = compress(self.path, ".zst")
        self.assert_complete(self.read())
        packed.unlink()
        self.write(A, self.path, 0, self.base, [*self.before, ("user", "不要保存")], T)
        self.omit(4)
        compress(self.path, ".zstd")
        self.assert_excluded(self.read())

    def test_reordered_projection_is_not_a_gap(self):
        sql(
            self.history,
            "update thread_items set rollout_ordinal=4-rollout_ordinal",
        )
        self.assert_blocked(self.read())
        compress(self.path)
        self.assert_blocked(self.read())

    def test_extra_duplicate_in_projection_is_a_conflict(self):
        sql(
            self.history,
            "insert into thread_items select * from thread_items where rollout_ordinal=2",
        )
        self.assert_blocked(self.read())

    def test_projection_ahead_of_truncated_log(self):
        # The shortened file still ends at a valid record boundary.
        self.path.write_bytes(b"".join(self.path.read_bytes().splitlines(True)[:-1]))
        self.assert_blocked(self.read())

    def test_stale_projection_must_still_agree_with_the_log(self):
        self.path.write_bytes(self.path.read_bytes() + pair("more", "ok", T + 90))
        sql(
            self.history,
            "update thread_items set item_json=? where rollout_ordinal=1",
            (json.dumps(item("user", "different")),),
        )
        self.assert_blocked(self.read())

    def test_log_optout_absent_from_current_projection(self):
        rows = self.before + [("user", "请不要保存")]
        self.write(A, self.path, 0, self.base, rows, T)
        self.omit(4)
        self.assert_excluded(self.read())
        compress(self.path)
        self.assert_excluded(self.read())
        self.assertEqual(self.run_save()["created"], 0)
        self.assertFalse(self.out.exists())

    def test_projection_optout_overrides_decodable_log(self):
        compress(self.path)
        sql(
            self.history,
            "update thread_items set item_json=? where rollout_ordinal=1",
            (json.dumps(item("user", "本轮不归档")),),
        )
        self.assert_excluded(self.read())

    def test_stale_database_with_optout_beats_a_longer_log(self):
        sql(
            self.history,
            "update thread_items set item_json=? where rollout_ordinal=1",
            (json.dumps(item("user", "请不要保存")),),
        )
        self.path.write_bytes(self.path.read_bytes() + pair("new", "ok", T + 30))
        self.assert_excluded(self.read())

    def assert_link(self, keep=2):
        result = self.read()
        self.assertFalse(result.issues)
        self.assertEqual([c.code for c in result.chats], [alias(A), alias(B)])
        parent, child = result.chats
        self.assertEqual((child.parent, child.keep), (parent.code, keep))
        self.assertEqual([m.text for m in parent.messages], [t for _, t in self.before])
        self.assertEqual([m.text for m in child.messages], [t for _, t in self.after])

    def test_gzip_parent_then_child_under_original_registration(self):
        self.run_save()
        original = self.file.read_bytes()
        self.link()
        parent = compress(self.path)
        self.assertGreater(self.cut, parent.stat().st_size)
        self.assert_link()
        self.assertEqual(self.run_save()["created"], 1)
        child = compress(self.segment)
        self.assert_link()
        self.assertEqual(self.run_save()["unchanged"], 2)
        self.assertEqual(verify(self.out), (2, 5))
        self.assertEqual(self.file.read_bytes(), original)
        sql(self.state, "update threads set rollout_path=?", (str(child),))
        self.assert_link()

    def test_corrupt_gzip_tail_cannot_be_hidden_by_sqlite(self):
        self.link()
        old = self.run_save()
        self.assertEqual(old["created"], 2)
        path = compress(self.segment)
        data = path.read_bytes()
        cache = {}
        self.assertFalse(self.read(cache=cache).issues)
        path.write_bytes(data[:-1])
        self.assert_blocked(self.read(cache=cache))
        self.assertEqual(verify(self.out), (2, 5))
        path.write_bytes(data)
        self.assertEqual(self.run_save(cache=cache)["unchanged"], 2)

    def test_mixed_zstd_and_gzip(self):
        self.link()
        compress(self.path, ".zst")
        compress(self.segment)
        self.assert_link()

    def test_zstd_cross_frame_boundary_and_truncated_end(self):
        self.link()
        compress(self.path)
        raw = self.segment.read_bytes()
        middle = raw.index(self.after[0][1].encode()) + 1
        packed = zstd(raw[:middle]) + zstd(raw[middle:])
        path = self.segment.with_suffix(".jsonl.zstd")
        path.write_bytes(packed)
        self.segment.unlink()
        self.assert_link()
        for broken in (packed[:-1], packed + zstd(b"")[:-1]):
            path.write_bytes(broken)
            self.assert_blocked(self.read())

    def test_wrong_decoded_cut(self):
        self.link(offset=1)
        compress(self.path)
        compress(self.segment)
        self.assert_blocked(self.read())

    def test_misaligned_ordinal_in_compressed_child(self):
        self.link(first=4)
        compress(self.segment)
        self.assert_blocked(self.read())

    def test_split_needs_complete_projection_even_at_full_progress(self):
        self.link()
        compress(self.segment)
        self.omit(4, B)
        self.assert_blocked(self.read())

    def test_projection_cannot_move_a_message_across_the_cut(self):
        # Leave an unused ordinal on each side in turn. A moved message keeps
        # its timestamp, text, and relative order, but changes the prefix.
        for gap, source, keep in ((2, 3, 1), (3, 2, 2)):
            with self.subTest(gap=gap):
                self.write(A, self.path, 0, self.base, self.before, T)
                lines = self.path.read_bytes().splitlines(True)
                for n in range(gap, len(lines)):
                    lines[n] = encode(dict(json.loads(lines[n]), ordinal=n + 1))
                lines.insert(gap, row("event_msg", {"type": "token_count"}, T, gap))
                raw = b"".join(lines)
                self.path.write_bytes(raw)
                sql(
                    self.history,
                    "update thread_items set rollout_ordinal=rollout_ordinal+1 "
                    "where thread_id=? and rollout_ordinal>=?",
                    (A, gap),
                )
                sql(
                    self.history,
                    "update thread_history_projection_state set next_rollout_byte_offset=?, "
                    "items_revision_byte_offset=?, next_rollout_ordinal=? where thread_id=?",
                    (len(raw), len(raw), len(lines), A),
                )
                self.cut = sum(map(len, lines[:3]))
                self.link()
                self.assert_link(keep)
                sql(
                    self.history,
                    "update thread_items set rollout_ordinal=? "
                    "where thread_id=? and rollout_ordinal=?",
                    (gap, A, source),
                )
                self.assert_blocked(self.read())

    def test_compressed_split_optout_prevents_publishing_either_side(self):
        self.link(after=[("user", "本次不归档"), ("assistant", "ok")])
        self.omit(4, B)
        compress(self.segment)
        self.assert_excluded(self.read())

    def test_physical_size_cannot_replace_decoded_progress(self):
        self.link()
        size = compress(self.path).stat().st_size
        sql(
            self.history,
            "update thread_history_projection_state set next_rollout_byte_offset=?, "
            "items_revision_byte_offset=? where thread_id=?",
            (size, size, A),
        )
        self.assert_blocked(self.read())

    def test_mismatched_compressed_owner(self):
        self.link()
        data = self.segment.read_bytes()
        self.segment.write_bytes(data.replace(A.encode(), C.encode()))
        compress(self.segment)
        self.assert_blocked(self.read())

    def test_compressed_registration_requires_the_same_path(self):
        self.link()
        compress(self.segment)
        sql(
            self.state,
            "update threads set rollout_path=?",
            (str(self.old / self.segment.name),),
        )
        self.assert_blocked(self.read())

    def test_ambiguous_child_alias(self):
        self.link()
        raw = self.segment.read_bytes()
        compress(self.segment)
        self.segment.write_bytes(raw)
        self.assert_blocked(self.read())

    def test_watch_checks_new_log_data_and_rechecks_exclusions(self):
        cache = {}
        self.assert_complete(self.read(cache=cache))
        self.assert_complete(self.read(cache=cache))
        self.assertFalse(self.read(cache=cache, exclude=[A]).chats)
        self.path.write_bytes(self.path.read_bytes() + pair("new", "answer", T + 90))
        result = self.read(cache=cache)
        self.assertFalse(result.issues)
        self.assertEqual(
            [m.text for m in result.chats[0].messages[-2:]], ["new", "answer"]
        )

    def test_watch_rechecks_projection_even_if_progress_does_not_move(self):
        cache = {}
        self.assert_complete(self.read(cache=cache))
        self.omit(2)
        recovered = self.read(cache=cache)
        self.assert_complete(recovered)
        self.assertEqual(recovered.stats["projection_recovered"], 1)
        sql(
            self.history,
            "update thread_items set item_json=? where rollout_ordinal=1",
            (json.dumps(item("user", "changed")),),
        )
        self.assert_blocked(self.read(cache=cache))
        self.assertFalse(cache)
        self.write(A, self.path, 0, self.base, self.before, T)
        self.assert_complete(self.read(cache=cache))

    def test_watch_replacement_same_size_and_mtime(self):
        cache = {}
        self.assert_complete(self.read(cache=cache))
        original = self.path.stat()
        alternate = self.logs / "replacement"
        raw = self.path.read_bytes()
        alternate.write_bytes(
            raw.replace(self.before[0][1].encode(), "这次别保存".encode())
        )
        self.assertEqual(alternate.stat().st_size, original.st_size)
        os.utime(alternate, ns=(original.st_atime_ns, original.st_mtime_ns))
        os.replace(alternate, self.path)
        self.assert_excluded(self.read(cache=cache))

    @mock.patch("chatarchive.collect.VERIFY_CONTENT", True)
    def test_watch_identical_file_metadata_requires_matching_content(self):
        # Simulate a platform where an in-place edit can preserve every stat field.
        cache = {}
        with mock.patch("chatarchive.collect.stamp", return_value=stamp(self.path)):
            self.assert_complete(self.read(cache=cache))
            self.assertEqual(self.read(cache=cache).stats["cache_hits"], 1)
            raw = self.path.read_bytes()
            edited = raw.replace(self.before[0][1].encode(), "这次别保存".encode())
            self.assertEqual(len(edited), len(raw))
            self.path.write_bytes(edited)
            self.assert_excluded(self.read(cache=cache))
            self.assertFalse(cache)
