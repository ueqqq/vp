import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wavelink

from cogs.music import Music


class MusicSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_uses_youtube_and_caps_results(self):
        tracks = [object() for _ in range(20)]
        with patch("cogs.music.wavelink.Playable.search", new=AsyncMock(return_value=tracks)) as search:
            results = await Music.search_tracks("test query")

        search.assert_awaited_once_with("test query", source=wavelink.TrackSource.YouTube)
        self.assertEqual(results, tracks[:15])


if __name__ == "__main__":
    unittest.main()
