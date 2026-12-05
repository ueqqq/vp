import shlex
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.music import Music


class MusicFfmpegTests(unittest.TestCase):
    def test_detects_host_ffmpeg(self):
        with patch("cogs.music.shutil.which", return_value="/usr/bin/ffmpeg"):
            self.assertEqual(Music.ffmpeg_executable(), "/usr/bin/ffmpeg")

    def test_reports_missing_host_ffmpeg(self):
        with patch("cogs.music.shutil.which", return_value=None):
            self.assertIsNone(Music.ffmpeg_executable())

    def test_ffmpeg_receives_safe_stream_headers(self):
        options = Music.ffmpeg_before_options(
            {"User-Agent": "Castro Player", "X-Bad": "value\r\n-injected"}
        )
        args = shlex.split(options)
        header_value = args[args.index("-headers") + 1]
        self.assertEqual(header_value, "User-Agent: Castro Player\r\n")


if __name__ == "__main__":
    unittest.main()
