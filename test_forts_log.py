# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

import forts_log as log


class LogTests(unittest.TestCase):
    def test_encodings_and_line_numbers(self):
        data = "连接\r\n\r\nLobbyDataUpdate failed\r\nLobbyDataUpdate failed\r\n"
        with TemporaryDirectory() as root:
            path = Path(root)/"log.txt"
            for encoding in ("utf-8-sig","utf-16","utf-16-le","utf-16-be","gb18030"):
                path.write_bytes(data.encode(encoding))
                text, _ = log.read_log(path)
                self.assertEqual(text, data)
                a = log.analyze_log(text)
                self.assertEqual(a["total_lines"], 4)
                errors = log.select_rows(a["rows"],"error",query="大厅")
                self.assertEqual([e["line"] for e in errors],[3,4])
                self.assertEqual(errors,log.select_rows(a["rows"],query="lobbydata"))

    def test_desync_context(self):
        row = log.parse_line(9,r"Could not open file ../users/123\desyncs\abc, error 123l")
        self.assertEqual(row["topic"],"sync")
        self.assertIn("文件打开失败",row["chinese"])
        warn = log.parse_line(10,"Warning: projectile a needs to exist in base version as it can cause desyncs")
        self.assertEqual(warn["level"],"warning")
        self.assertIn("可能",warn["chinese"])
        self.assertIn("检测到不同步",log.parse_line(11,"Desync detected at frame 999")["chinese"])

    def test_chat_and_player_names(self):
        chat = log.parse_line(1,"[HL=1234]Bob[/HL]: Error: connection failed")
        self.assertEqual(chat["level"],"chat")
        row = log.parse_line(2,"  0: PlayerLoading progress 40% state PlayerLoading (blocking)")
        self.assertIn("PlayerLoading",row["chinese"])
        self.assertIn("正在加载",row["chinese"])
        self.assertEqual(row["original"][:2],"  ")

    def test_privacy_and_replay(self):
        sample = "Connected to 192.0.2.1 (76561190000000000)"
        masked = log.parse_line(1,sample)
        for key in ("original","chinese"):
            self.assertNotIn("192.0.2.1", masked[key])
            self.assertNotIn("76561190000000000",masked[key])
        self.assertEqual(log.parse_line(1,sample,False)["original"],sample)
        self.assertIn("1.40.0.1",log.redact("Forts Version: 1.40.0.1 r1"))
        self.assertEqual(log.parse_line(1,r"Replay saved as replays\Forts A.fwr")["replay"],"Forts A.fwr")

    def test_export_unrecognized_and_pagination(self):
        a=log.analyze_log("SteamAPI_Init succeeded\n"*1000+"new_custom_message")
        self.assertEqual(a["rows"][-1]["status"],"unknown")
        with TemporaryDirectory() as root:
            txt, js=log.save_log(a,root)
            self.assertNotEqual((txt,js),log.save_log(a,root))
            self.assertIn("new_custom_message",txt.read_text("utf-8-sig"))
            self.assertEqual(json.loads(js.read_text("utf-8"))["rows"],a["rows"])
            self.assertEqual(len(log.select_rows(a["rows"],"unknown")),1)

if __name__=="__main__":
    unittest.main()
