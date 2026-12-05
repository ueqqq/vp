import sys
import types
import unittest
from unittest.mock import patch

from votes.scraper import VoteScraper


class CloudflareSessionTests(unittest.TestCase):
    def test_cloudflare_session_closes_on_success_and_http_error(self):
        for status, expected in ((200, ("<html>ok</html>", "")), (403, (None, "HTTP 403"))):
            with self.subTest(status=status):
                class FakeResponse:
                    status_code = status
                    text = "<html>ok</html>"

                class FakeCloudscraper:
                    closed = False

                    def __enter__(self):
                        return self

                    def __exit__(self, exc_type, exc_value, traceback):
                        self.closed = True

                    def get(self, url, timeout):
                        return FakeResponse()

                fake_scraper = FakeCloudscraper()
                fake_module = types.ModuleType("cloudscraper")
                fake_module.create_scraper = lambda: fake_scraper

                with patch.dict(sys.modules, {"cloudscraper": fake_module}):
                    result = VoteScraper._fetch_cloudflare("https://example.test")

                self.assertEqual(result, expected)
                self.assertTrue(fake_scraper.closed)


if __name__ == "__main__":
    unittest.main()
