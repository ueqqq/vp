import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.music import Music


class MusicFfmpegTests(unittest.TestCase):
    def test_prefers_bundled_ffmpeg(self):
        bundled = Mock()
        bundled.get_ffmpeg_exe.return_value = "bundled-ffmpeg"
        with patch("cogs.music.imageio_ffmpeg", bundled):
            with patch("cogs.music.shutil.which") as system_ffmpeg:
                self.assertEqual(Music.ffmpeg_executable(), "bundled-ffmpeg")
                system_ffmpeg.assert_not_called()

    def test_falls_back_to_host_ffmpeg(self):
        with patch("cogs.music.imageio_ffmpeg", None):
            with patch("cogs.music.shutil.which", return_value="/usr/bin/ffmpeg"):
                self.assertEqual(Music.ffmpeg_executable(), "/usr/bin/ffmpeg")


if __name__ == "__main__":
    unittest.main()
