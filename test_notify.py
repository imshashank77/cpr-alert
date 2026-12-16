import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import notify


class NotifyTest(unittest.TestCase):
    def test_load_env_reads_file_without_overriding(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / ".env"
            path.write_text("# comment\nNTFY_TOPIC='my-topic'\nTELEGRAM_CHAT_ID=1\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "999"}, clear=True):
                notify.load_env(path)
                self.assertEqual(os.environ["NTFY_TOPIC"], "my-topic")
                self.assertEqual(os.environ["TELEGRAM_CHAT_ID"], "999")

    def test_channels_need_both_telegram_values(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "x"}, clear=True):
            self.assertEqual(notify.channels(), [])
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "x", "TELEGRAM_CHAT_ID": "1",
                                          "NTFY_TOPIC": "t"}, clear=True):
            self.assertEqual(notify.channels(), ["telegram", "ntfy"])

    def test_failed_send_does_not_raise(self):
        with mock.patch.dict(os.environ, {"NTFY_TOPIC": "t"}, clear=True), \
                mock.patch("notify.urllib.request.urlopen", side_effect=OSError("offline")), \
                mock.patch("builtins.print"):
            self.assertEqual(notify.send("hi"), [])


if __name__ == "__main__":
    unittest.main()
