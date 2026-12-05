import unittest

from config import VOTE_SITES
from vote.scraper import AdvancedVoteScraper


class VoteCountParsingTests(unittest.TestCase):
    def setUp(self):
        self.scraper = AdvancedVoteScraper()
        self.sites = {site["name"]: site for site in VOTE_SITES}

    def test_parse_count_keeps_comma_separated_thousands(self):
        self.assertEqual(self.scraper._parse_count("7,820 votes"), 7820)
        self.assertEqual(self.scraper._parse_count("1,234,567"), 1234567)

    def test_extracts_minecraft_mp_count(self):
        html = """
        <table><tr><td><strong>Vote(s)</strong></td><td>7,820</td></tr></table>
        """
        self.assertEqual(
            self.scraper._extract_with_beautifulsoup(html, "Minecraft-MP"),
            7820,
        )

    def test_extracts_minecraftservers_count(self):
        html = """
        <div class="row"><div>Votes</div><div>8,190</div></div>
        """
        self.assertEqual(
            self.scraper._extract_with_beautifulsoup(html, "MinecraftServers.org"),
            8190,
        )

    def test_extracts_server_list_count(self):
        html = "<p>6,897 Players have voted for this server in total.</p>"
        self.assertEqual(
            self.scraper._extract_with_beautifulsoup(html, "Minecraft-Server-List"),
            6897,
        )

    def test_regex_fallback_keeps_comma_separated_count(self):
        html = '<td><strong>Vote(s)</strong></td><td>7,820</td>'
        self.assertEqual(
            self.scraper._extract_with_regex(html, self.sites["Minecraft-MP"]),
            7820,
        )

    def test_failed_sites_are_marked_stale_until_recovered(self):
        name = "Minecraft-MP"
        self.scraper.site_health[name]["total_scrapes"] = 1
        self.scraper._record_failure(name)
        self.assertIn(name, self.scraper.get_stats()["stale_sites"])
        self.assertEqual(self.scraper.get_site_health(name)["uptime"], 0.0)

        self.scraper.site_health[name]["total_scrapes"] = 2
        self.scraper._record_success(name, 7820)
        self.assertNotIn(name, self.scraper.get_stats()["stale_sites"])


if __name__ == "__main__":
    unittest.main()
