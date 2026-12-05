"""Simple music player (Musico-style basics).

Requires: `yt-dlp`, Discord voice dependencies, and host FFmpeg.
Works for YouTube / many direct links. Queue is per-guild.
"""

from __future__ import annotations

import asyncio
import logging
import shlex
import shutil
from collections import deque
from dataclasses import dataclass, field
from typing import Deque

import discord
from discord import app_commands
from discord.ext import commands

from core import config as cfg
from core.ui import ModuleDisabled, embed, reply, success, error

log = logging.getLogger("castro.music")

try:
    import yt_dlp
except ImportError:  # pragma: no cover
    yt_dlp = None

YTDL_OPTS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
    "extract_flat": False,
}

FFMPEG_OPTS = {
    "before_options": "-hide_banner -loglevel quiet -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}


@dataclass
class Track:
    title: str
    url: str
    webpage_url: str
    duration: int | None
    http_headers: dict[str, str]
    requester: discord.Member


@dataclass
class GuildPlayer:
    voice: discord.VoiceClient | None = None
    queue: Deque[Track] = field(default_factory=deque)
    current: Track | None = None
    playing: bool = False
    text_channel: discord.abc.Messageable | None = None


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}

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

    @staticmethod
    def ffmpeg_executable() -> str | None:
        return shutil.which("ffmpeg")

    @staticmethod
    def ffmpeg_before_options(headers: dict[str, str]) -> str:
        safe_headers = []
        for key, value in headers.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            if not key or any(char in key + value for char in "\r\n\x00"):
                continue
            safe_headers.append(f"{key}: {value}\r\n")
        options = FFMPEG_OPTS["before_options"]
        if safe_headers:
            options += " -headers " + shlex.quote("".join(safe_headers))
        return options

    async def notify_playback_error(self, player: GuildPlayer, message: str) -> None:
        if player.text_channel is None:
            log.error("cannot report playback error: no text channel is available")
            return
        try:
            await player.text_channel.send(embed=error("Playback failed", message))
        except discord.HTTPException:
            log.exception("could not send playback error message")

    async def ensure_voice(self, interaction: discord.Interaction) -> discord.VoiceClient | None:
        if not interaction.user.voice or not interaction.user.voice.channel:
            await reply(interaction, embed=error("Not in voice", "Join a voice channel first, then try again."))
            return None
        guild = interaction.guild
        if guild is None or guild.me is None:
            await reply(interaction, "❌ I couldn't verify my voice permissions in this server.")
            return None
        player = self.get_player(interaction.guild_id)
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
        if player.voice and player.voice.is_connected():
            if player.voice.channel.id != channel.id:
                await player.voice.move_to(channel)
            return player.voice
        try:
            player.voice = await channel.connect(timeout=15, reconnect=True)
            return player.voice
        except Exception as exc:
            log.exception("voice connect failed")
            await reply(interaction, f"❌ Could not join voice: {exc}")
            return None

    def _extract(self, query: str) -> list[Track]:
        if yt_dlp is None:
            raise RuntimeError("yt-dlp is not installed")
        with yt_dlp.YoutubeDL(YTDL_OPTS) as ydl:
            info = ydl.extract_info(query, download=False)
            entries = info.get("entries") or [info]
            tracks = []
            for e in entries[:15]:  # safety limit for playlists
                if not e:
                    continue
                headers = e.get("http_headers") or {}
                if not isinstance(headers, dict):
                    headers = {}
                tracks.append(
                    Track(
                        title=e.get("title") or "Unknown",
                        url=e.get("url") or e.get("webpage_url"),
                        webpage_url=e.get("webpage_url") or e.get("url") or query,
                        duration=e.get("duration"),
                        http_headers=headers,
                        requester=None,  # filled later
                    )
                )
            return tracks

    async def play_next(self, guild_id: int) -> None:
        player = self.get_player(guild_id)
        if not player.queue:
            player.current = None
            player.playing = False
            return
        if not player.voice or not player.voice.is_connected():
            # Voice was lost (kicked, disconnect, leave). Clear state instead of crashing.
            player.queue.clear()
            player.current = None
            player.playing = False
            player.voice = None
            return
        track = player.queue.popleft()
        player.current = track
        player.playing = True

        def after_play(err):
            try:
                asyncio.run_coroutine_threadsafe(self.track_finished(guild_id, err), self.bot.loop)
            except RuntimeError:
                log.debug("music event loop closed before track cleanup")

        try:
            source = discord.FFmpegOpusAudio(
                track.url,
                executable=self.ffmpeg_executable(),
                bitrate=128,
                codec="libopus",
                before_options=self.ffmpeg_before_options(track.http_headers),
                options=FFMPEG_OPTS["options"],
            )
            player.voice.play(source, after=after_play)
            log.info("started audio playback in guild %s", guild_id)
        except (discord.DiscordException, OSError, RuntimeError):
            log.exception("failed to start track: %s", track.title)
            player.current = None
            player.playing = False
            await self.notify_playback_error(
                player,
                "I found the song but couldn't start its audio. Check the FFmpeg and yt-dlp "
                "installation in the bot logs; I'll try the next queued track.",
            )
            await self.play_next(guild_id)

    async def track_finished(self, guild_id: int, playback_error: Exception | None) -> None:
        player = self.get_player(guild_id)
        if playback_error is not None:
            log.error("audio stream failed (%s)", type(playback_error).__name__)
            await self.notify_playback_error(
                player,
                "The audio stream failed, so I skipped this track. Check the bot logs for details.",
            )
        else:
            log.info("audio track ended in guild %s", guild_id)
        await self.play_next(guild_id)

    # ── slash commands ────────────────────────────────────────────────────────
    @app_commands.command(name="play", description="Play a song or add it to the queue")
    @app_commands.describe(query="Song name or URL")
    async def play(self, interaction: discord.Interaction, query: str):
        if yt_dlp is None:
            return await reply(interaction, "❌ Music is not available (yt-dlp missing).")
        if self.ffmpeg_executable() is None:
            return await reply(
                interaction,
                "❌ Audio playback is unavailable: FFmpeg was not found. Install the project "
                "requirements and make sure FFmpeg is installed on the host and available on PATH.",
            )
        # Defer FIRST: joining voice can take several seconds, and Discord drops the interaction after 3.
        await interaction.response.defer(ephemeral=True)
        voice = await self.ensure_voice(interaction)
        if voice is None:
            return
        try:
            tracks = await asyncio.to_thread(self._extract, query)
        except Exception as exc:
            return await interaction.followup.send(f"❌ Could not load: {exc}", ephemeral=True)
        if not tracks:
            return await interaction.followup.send("❌ Nothing found.", ephemeral=True)

        player = self.get_player(interaction.guild_id)
        player.text_channel = interaction.channel
        for t in tracks:
            t.requester = interaction.user
            player.queue.append(t)

        first = tracks[0]
        msg = f"✅ Queued **{first.title}**"
        if len(tracks) > 1:
            msg += f" (+{len(tracks)-1} more)"
        await interaction.followup.send(msg, ephemeral=True)

        if not player.playing:
            await self.play_next(interaction.guild_id)

    @app_commands.command(name="audiotest", description="Play a short test tone to check voice audio")
    async def audiotest(self, interaction: discord.Interaction):
        if self.ffmpeg_executable() is None:
            return await reply(interaction, "❌ FFmpeg was not found on the host.")
        await interaction.response.defer(ephemeral=True)
        voice = await self.ensure_voice(interaction)
        if voice is None:
            return
        player = self.get_player(interaction.guild_id)
        if voice.is_playing() or voice.is_paused() or player.queue:
            return await interaction.followup.send(
                "Stop the current track and clear the queue before running the audio test.",
                ephemeral=True,
            )

        def after_test(err):
            if err:
                log.error("audio test failed (%s)", type(err).__name__)
            else:
                log.info("audio test ended in guild %s", interaction.guild_id)

        try:
            source = discord.FFmpegOpusAudio(
                "sine=frequency=880:duration=5",
                executable=self.ffmpeg_executable(),
                bitrate=96,
                codec="libopus",
                before_options="-f lavfi -hide_banner -loglevel quiet",
                options="-vn",
            )
            voice.play(source, after=after_test)
        except (discord.DiscordException, OSError, RuntimeError):
            log.exception("could not start audio test")
            return await interaction.followup.send(
                "❌ I couldn't start the voice audio test. Check the Wispbyte logs.",
                ephemeral=True,
            )
        log.info("started audio test in guild %s", interaction.guild_id)
        await interaction.followup.send(
            "Playing a five-second test tone. If it is silent, the issue is in Discord voice output, not YouTube.",
            ephemeral=True,
        )

    @app_commands.command(name="skip", description="Skip the current track")
    async def skip(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if not player.voice or not player.playing:
            return await reply(interaction, embed=error("Nothing playing", "There is no track currently playing."))
        player.voice.stop()
        await reply(interaction, embed=success("Skipped", "Playing the next track (if any)."))

    @app_commands.command(name="stop", description="Stop playback and clear the queue")
    async def stop(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        player.queue.clear()
        if player.voice and player.voice.is_playing():
            player.voice.stop()
        player.playing = False
        player.current = None
        await reply(interaction, embed=success("Stopped", "Playback stopped and the queue was cleared."))

    @app_commands.command(name="pause", description="Pause the current track")
    async def pause(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if player.voice and player.voice.is_playing():
            player.voice.pause()
            await reply(interaction, embed=success("Paused", "Playback is paused. Use `/resume` to continue."))
        else:
            await reply(interaction, embed=error("Nothing playing", "There is no track currently playing."))

    @app_commands.command(name="resume", description="Resume playback")
    async def resume(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if player.voice and player.voice.is_paused():
            player.voice.resume()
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
        for i, t in enumerate(list(player.queue)[:12], 1):
            lines.append(f"`{i}.` {t.title}")
        if len(player.queue) > 12:
            lines.append(f"… and {len(player.queue) - 12} more")
        await reply(interaction, embed=embed("Queue", "\n".join(lines), cfg.BLUE))

    @app_commands.command(name="nowplaying", description="Show the track that is playing")
    async def nowplaying(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        if not player.current:
            return await reply(interaction, embed=error("Nothing playing", "There is no track currently playing."))
        t = player.current
        if player.voice and player.voice.is_playing():
            state = "Audio source: active"
        elif player.voice and player.voice.is_paused():
            state = "Audio source: paused"
        else:
            state = "Audio source: not active"
        em = embed(
            "Now Playing",
            f"**{t.title}**\nRequested by {t.requester.mention}\n\n{state}",
            cfg.RED,
        )
        if t.webpage_url:
            em.url = t.webpage_url
        await reply(interaction, embed=em)

    @app_commands.command(name="leave", description="Disconnect the bot from voice")
    async def leave(self, interaction: discord.Interaction):
        player = self.get_player(interaction.guild_id)
        player.queue.clear()
        player.current = None
        player.playing = False
        if player.voice and player.voice.is_connected():
            await player.voice.disconnect()
            player.voice = None
        await reply(interaction, embed=success("Disconnected", "Left the voice channel."))


async def setup(bot):
    await bot.add_cog(Music(bot))
