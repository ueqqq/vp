"""Lavalink-backed music player.

The Lavalink node may run on a separate machine from the Discord bot.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Deque

import aiohttp
import discord
import wavelink
from discord import app_commands
from discord.ext import commands

from core import config as cfg
from core.ui import ModuleDisabled, embed, error, reply, success

log = logging.getLogger("castro.music")


@dataclass
class Track:
    playable: wavelink.Playable
    requester: discord.Member

    @property
    def title(self) -> str:
        return self.playable.title

    @property
    def webpage_url(self) -> str | None:
        return self.playable.uri

    @property
    def duration(self) -> int | None:
        if self.playable.is_stream:
            return None
        return self.playable.length // 1000


@dataclass
class GuildPlayer:
    voice: wavelink.Player | None = None
    queue: Deque[Track] = field(default_factory=deque)
    current: Track | None = None
    playing: bool = False
    text_channel: discord.abc.Messageable | None = None


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}
        self._node_lock = asyncio.Lock()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise ModuleDisabled("Music only works inside the server.")
        if not self.bot.settings.enabled(interaction.guild_id, "music"):
            raise ModuleDisabled("The music player is turned off on this server.")
        return True

    def get_player(self, guild_id: int) -> GuildPlayer:
        if guild_id not in self.players:
            self.players[guild_id] = GuildPlayer()
        return self.players[guild_id]

    async def ensure_lavalink(self) -> bool:
        nodes = wavelink.Pool.nodes
        if any(node.status is wavelink.NodeStatus.CONNECTED for node in nodes.values()):
            return True
        if not cfg.LAVALINK_URI or not cfg.LAVALINK_PASSWORD:
            log.error("Lavalink is not configured")
            return False

        async with self._node_lock:
            nodes = wavelink.Pool.nodes
            if any(node.status is wavelink.NodeStatus.CONNECTED for node in nodes.values()):
                return True
            if nodes:
                try:
                    nodes = await wavelink.Pool.reconnect()
                except (aiohttp.ClientError, asyncio.TimeoutError, wavelink.WavelinkException):
                    log.exception("could not reconnect to Lavalink")
                    return False
                return any(node.status is wavelink.NodeStatus.CONNECTED for node in nodes.values())
            node = wavelink.Node(
                identifier="castro-audio",
                uri=cfg.LAVALINK_URI,
                password=cfg.LAVALINK_PASSWORD,
                client=self.bot,
                retries=0,
            )
            try:
                nodes = await wavelink.Pool.connect(nodes=[node], client=self.bot)
            except (aiohttp.ClientError, asyncio.TimeoutError, wavelink.WavelinkException):
                log.exception("could not connect to Lavalink")
                return False
            if not nodes:
                log.error("Lavalink did not connect; check the PC node, tunnel, URI, and password")
                return False
            log.info("connected to Lavalink node %s", node.identifier)
            return True

    async def notify_playback_error(self, player: GuildPlayer, message: str) -> None:
        if player.text_channel is None:
            log.error("cannot report playback error: no text channel is available")
            return
        try:
            await player.text_channel.send(embed=error("Playback failed", message))
        except discord.HTTPException:
            log.exception("could not send playback error message")

    async def ensure_voice(self, interaction: discord.Interaction) -> wavelink.Player | None:
        if not interaction.user.voice or not interaction.user.voice.channel:
            await reply(interaction, embed=error("Not in voice", "Join a voice channel first, then try again."))
            return None
        guild = interaction.guild
        if guild is None or guild.me is None:
            await reply(interaction, "❌ I couldn't verify my voice permissions in this server.")
            return None

        channel = interaction.user.voice.channel
        permissions = channel.permissions_for(guild.me)
        if not permissions.connect:
            await reply(interaction, "❌ I need the **Connect** permission in this voice channel.")
            return None
        if not permissions.speak:
            await reply(
                interaction,
                "❌ I can join, but I can't speak in this voice channel. Give Castro the **Speak** "
                "permission in this channel's permissions and try again.",
            )
            return None
        if not await self.ensure_lavalink():
            await reply(
                interaction,
                "❌ Castro's audio server is offline. Start Lavalink and its secure tunnel on the PC, "
                "then check `LAVALINK_URI` and `LAVALINK_PASSWORD` in Wispbyte.",
            )
            return None

        player = self.get_player(interaction.guild_id)
        existing = guild.voice_client
        if isinstance(existing, wavelink.Player):
            player.voice = existing
            if existing.channel.id != channel.id:
                try:
                    await existing.move_to(channel, timeout=15, self_deaf=True)
                except (discord.DiscordException, wavelink.ChannelTimeoutException, asyncio.TimeoutError):
                    log.exception("voice move failed")
                    await reply(interaction, "❌ Could not move Castro to your voice channel.")
                    return None
            return existing

        if existing is not None:
            await existing.disconnect(force=True)
        try:
            player.voice = await channel.connect(
                cls=wavelink.Player,
                timeout=15,
                reconnect=True,
                self_deaf=True,
            )
            return player.voice
        except (discord.DiscordException, wavelink.ChannelTimeoutException, asyncio.TimeoutError):
            log.exception("voice connect failed")
            await reply(interaction, "❌ Could not connect to the voice channel.")
            return None

    @staticmethod
    async def search_tracks(query: str) -> list[wavelink.Playable]:
        results = await wavelink.Playable.search(query, source=wavelink.TrackSource.YouTube)
        if isinstance(results, wavelink.Playlist):
            return list(results.tracks[:15])
        return list(results[:15])

    async def play_next(self, guild_id: int) -> None:
        player = self.get_player(guild_id)
        if not player.queue:
            player.current = None
            player.playing = False
            return
        if not player.voice or not player.voice.connected:
            player.queue.clear()
            player.current = None
            player.playing = False
            player.voice = None
            return

        track = player.queue.popleft()
        player.current = track
        player.playing = True
        try:
            await player.voice.play(track.playable, volume=100)
            log.info("started Lavalink playback in guild %s", guild_id)
        except (aiohttp.ClientError, discord.DiscordException, wavelink.WavelinkException):
            log.exception("failed to start track: %s", track.title)
            player.current = None
            player.playing = False
            await self.notify_playback_error(
                player,
                "I found the song but Lavalink couldn't start it. Check the PC node logs; I'll try the next track.",
            )
            await self.play_next(guild_id)

    @commands.Cog.listener()
    async def on_wavelink_track_end(self, payload: wavelink.TrackEndEventPayload) -> None:
        voice = payload.player
        if voice is None or voice.guild is None or payload.reason == "replaced":
            return
        player = self.players.get(voice.guild.id)
        if player is None:
            return
        if player.current and player.current.playable.encoded == payload.track.encoded:
            player.current = None
            player.playing = False
        await self.play_next(voice.guild.id)

    # ── slash commands ────────────────────────────────────────────────────────
    @app_commands.command(name="play", description="Play a song or add it to the queue")
    @app_commands.describe(query="Song name or URL")
    async def play(self, interaction: discord.Interaction, query: str):
        await interaction.response.defer(ephemeral=True)
        voice = await self.ensure_voice(interaction)
        if voice is None:
            return
        try:
            tracks = await self.search_tracks(query)
        except (aiohttp.ClientError, wavelink.WavelinkException):
            log.exception("Lavalink search failed")
            return await interaction.followup.send(
                "❌ Lavalink couldn't search for that track. Check the PC node logs and YouTube plugin.",
                ephemeral=True,
            )
        if not tracks:
            return await interaction.followup.send("❌ Nothing found.", ephemeral=True)

        player = self.get_player(interaction.guild_id)
        player.voice = voice
        player.text_channel = interaction.channel
        for playable in tracks:
            player.queue.append(Track(playable=playable, requester=interaction.user))

        first = tracks[0]
        msg = f"✅ Queued **{first.title}**"
        if len(tracks) > 1:
            msg += f" (+{len(tracks) - 1} more)"
        await interaction.followup.send(msg, ephemeral=True)

        if not player.playing:
            await self.play_next(interaction.guild_id)

    @app_commands.command(name="audiotest", description="Test audio through the Lavalink server")
    async def audiotest(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        voice = await self.ensure_voice(interaction)
        if voice is None:
            return
        player = self.get_player(interaction.guild_id)
        if voice.playing or voice.paused or player.queue:
            return await interaction.followup.send(
                "Stop the current track and clear the queue before running the audio test.",
                ephemeral=True,
            )
        try:
            tracks = await self.search_tracks("1 kHz test tone 5 seconds")
        except (aiohttp.ClientError, wavelink.WavelinkException):
            log.exception("Lavalink audio-test search failed")
            return await interaction.followup.send(
                "❌ Lavalink couldn't load the test audio. Check the PC node logs.",
                ephemeral=True,
            )
        if not tracks:
            return await interaction.followup.send(
                "❌ Lavalink couldn't find test audio. Try `/play` with a song URL to test playback.",
                ephemeral=True,
            )

        player.voice = voice
        player.text_channel = interaction.channel
        player.current = Track(playable=tracks[0], requester=interaction.user)
        player.playing = True
        try:
            await voice.play(tracks[0], end=5000, volume=100)
        except (aiohttp.ClientError, discord.DiscordException, wavelink.WavelinkException):
            player.current = None
            player.playing = False
            log.exception("could not start Lavalink audio test")
            return await interaction.followup.send(
                "❌ Lavalink couldn't start the audio test. Check the PC node logs.",
                ephemeral=True,
            )
        await interaction.followup.send(
            "Playing a short YouTube test tone through Lavalink. If this is silent, check the Lavalink and tunnel logs.",
            ephemeral=True,
        )

    @app_commands.command(name="skip", description="Skip the current track")
    async def skip(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if not player.voice or not player.playing:
            return await reply(interaction, embed=error("Nothing playing", "There is no track currently playing."))
        await player.voice.skip(force=True)
        await reply(interaction, embed=success("Skipped", "Playing the next track (if any)."))

    @app_commands.command(name="stop", description="Stop playback and clear the queue")
    async def stop(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        player.queue.clear()
        if player.voice and player.voice.playing:
            await player.voice.stop(force=True)
        player.playing = False
        player.current = None
        await reply(interaction, embed=success("Stopped", "Playback stopped and the queue was cleared."))

    @app_commands.command(name="pause", description="Pause the current track")
    async def pause(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if player.voice and player.voice.playing:
            await player.voice.pause(True)
            await reply(interaction, embed=success("Paused", "Playback is paused. Use `/resume` to continue."))
        else:
            await reply(interaction, embed=error("Nothing playing", "There is no track currently playing."))

    @app_commands.command(name="resume", description="Resume playback")
    async def resume(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if player.voice and player.voice.paused:
            await player.voice.pause(False)
            await reply(interaction, embed=success("Resumed", "Playback continues."))
        else:
            await reply(interaction, embed=error("Nothing paused", "There is nothing paused right now."))

    @app_commands.command(name="queue", description="Show the current queue")
    async def queue(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if not player.current and not player.queue:
            return await reply(interaction, embed=error("Empty queue", "Nothing is queued right now."))
        lines = []
        if player.current:
            lines.append(f"**Now:** {player.current.title}")
        for i, track in enumerate(list(player.queue)[:12], 1):
            lines.append(f"`{i}.` {track.title}")
        if len(player.queue) > 12:
            lines.append(f"… and {len(player.queue) - 12} more")
        await reply(interaction, embed=embed("Queue", "\n".join(lines), cfg.BLUE))

    @app_commands.command(name="nowplaying", description="Show the track that is playing")
    async def nowplaying(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if not player.current:
            return await reply(interaction, embed=error("Nothing playing", "There is no track currently playing."))
        track = player.current
        if player.voice and player.voice.paused:
            state = "Audio source: paused"
        elif player.voice and player.voice.playing:
            state = "Audio source: active"
        else:
            state = "Audio source: not active"
        em = embed(
            "Now Playing",
            f"**{track.title}**\nRequested by {track.requester.mention}\n\n{state}",
            cfg.RED,
        )
        if track.webpage_url:
            em.url = track.webpage_url
        await reply(interaction, embed=em)

    @app_commands.command(name="leave", description="Disconnect the bot from voice")
    async def leave(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        player.queue.clear()
        player.current = None
        player.playing = False
        if player.voice and player.voice.connected:
            await player.voice.disconnect()
            player.voice = None
        await reply(interaction, embed=success("Disconnected", "Left the voice channel."))


async def setup(bot):
    await bot.add_cog(Music(bot))
