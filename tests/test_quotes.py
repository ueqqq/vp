import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.quotes import Quotes


class FakeSettings:
    def __init__(self, enabled):
        self.enabled_by_guild = enabled

    def enabled(self, guild_id, module):
        return self.enabled_by_guild[guild_id]

    def channel(self, guild, name):
        return guild.channel


class FakeGuild:
    def __init__(self, guild_id, channel):
        self.id = guild_id
        self.channel = channel


class FakeBot:
    def __init__(self, guilds, settings):
        self.guilds = guilds
        self.settings = settings


class QuoteScheduleTests(unittest.TestCase):
    def test_disabled_guild_is_not_a_quote_destination_or_scheduler(self):
        disabled = FakeGuild(1, object())
        enabled = FakeGuild(2, object())
        quotes = object.__new__(Quotes)
        quotes.bot = FakeBot([disabled, enabled], FakeSettings({1: False, 2: True}))

        self.assertIs(quotes._primary_guild(), enabled)
        self.assertEqual(list(quotes._quote_destinations()), [(enabled, enabled.channel)])


if __name__ == "__main__":
    unittest.main()
