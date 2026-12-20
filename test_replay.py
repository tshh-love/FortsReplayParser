# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small synthetic records for the 1.40 decoder. No game files required."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import forts_ai_parser as app


def record(code, body, player=0, tag=bytes(8), inner=None):
    return struct.pack("<B8sB2xI", code, tag, code if inner is None else inner, player) + body


def tick(frame):
    return (record(0xc2, struct.pack("<I", frame + 2)),
            record(0xc4, struct.pack("<I17Q", frame, *range(17))))


def script(label):
    body = struct.pack("<128s192s64s", b"Test", "测试".encode(), label)
    return record(0xea, body, 7, b"12345678")


def report(*messages, end=2):
    match = dict(format_version=1400, game_version="1.40.0", frames=end, seconds=end/25,
                 start_frame=2, start_seconds=2/25, recorded_seconds=(end-2)/25,
                 map="test", ranked=False, multiplayer=True, sandbox=False,
                 options=["123"], ai=[], commanders={},
                 players=[dict(id=7, team=101, slot=0, side=1, name="sample")])
    data = b"".join(struct.pack("<II", 0xabababab, len(msg)) + msg for msg in messages)
    with patch.object(app, "replay_blocks", return_value=[data]):
        return app.decode(None, match, "sample.fwr", None, None)


class Replay1400(unittest.TestCase):
    def test_script_labels_and_export(self):
        msg = script(b"123")
        for lang in ("zh", "en"):
            token = app.language.set(lang)
            try:
                a = report(*tick(2), msg, script(b"scripts/test.lua"))
                self.assertEqual(a["integrity"]["invalid_record_types"], {})
                self.assertIsNone(a["integrity"]["message_digests"]["algorithm"])
                self.assertEqual(a["events"][0]["raw_body_hex"], msg[16:].hex())
                self.assertEqual(a["events"][0]["message_tag_hex"], msg[1:9].hex())
                self.assertEqual(a["events"][0]["argument_text"], "测试")
                self.assertTrue(a["events"][0]["script_source_in_options"])
                self.assertEqual(a["events"][1]["script_source_kind"], "lua_path")
                filtered = app.filter_report(a, {101}, script_source="123")
                self.assertEqual(filtered["action_counts"], {"script":1})
                self.assertEqual(len(a["events"]), 2)
                with tempfile.TemporaryDirectory() as folder:
                    md, js, text = app.save_reports(filtered, Path(folder))
                    self.assertIn("123", text)
                    self.assertNotIn("scripts/test.lua", text)
                    self.assertNotIn("MD5", text)
                    self.assertEqual(md.read_text(encoding="utf8"), text)
                    self.assertEqual(json.loads(js.read_text(encoding="utf8"))["events"], [a["events"][0]])
            finally:
                app.language.reset(token)

    def test_tick_and_cursor(self):
        cursor = record(0x98, struct.pack("<IffB", 7, 1.5, -2, 0), 7, inner=0x97)
        a = report(*tick(2), cursor, end=4)
        self.assertTrue(a["integrity"]["complete"])
        self.assertEqual(a["integrity"]["last_sync_frame"], 2)
        self.assertEqual(a["integrity"]["last_tick_boundary"], 4)
        self.assertEqual(a["cursor"]["positions"][0]["y"], -2)
        self.assertEqual(a["synchronization"]["records"][0]["values"]["Lag"], "0x0000000000000010")

    def test_malformed_and_missing_records(self):
        a = report(*tick(2), script(b"123")[:-1], *tick(6), end=6)
        self.assertFalse(a["integrity"]["complete"])
        self.assertEqual(a["integrity"]["sync_discontinuities"], 1)
        self.assertEqual(a["integrity"]["invalid_record_types"], {"0xea":1})
        self.assertFalse(report(*tick(2), end=20)["integrity"]["complete"])

    def test_firing_offsets(self):
        fire = record(0xce, struct.pack("<IIBffffBB", 1, 321, 1, 0.5, 0.25, 5, 7, 0, 0), 7)
        a = report(*tick(2), fire)
        number, event = app.shot_list(a)[0]
        self.assertEqual((number,event["device"],event["angle"],event["aim_t"]), (1,321,0.5,0.25))
        self.assertEqual((event["x"],event["y"],event["fort_team"]), (5,7,101))


if __name__ == "__main__":
    unittest.main()
