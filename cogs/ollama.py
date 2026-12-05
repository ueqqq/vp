"""Answer direct Castro mentions with a configured Ollama chat model."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time

import aiohttp
import discord
from discord.ext import commands

from core import config as cfg
from core.ui import embed

log = logging.getLogger("castro.ollama")

PROMPT_LIMIT = 1500
RESPONSE_LIMIT = 1800
USER_COOLDOWN = 15
SYSTEM_PROMPT = (
    "You are Castro, a helpful AI assistant in a Minecraft nation Discord server. "
    "Reply concisely in the language the user used. You cannot see Discord server data, "
    "change settings, moderate members, or perform actions; never claim that you did."
)


class OllamaResponseError(Exception):
    """The Ollama endpoint returned an unusable response."""


def parse_ollama_response(payload: object) -> str:
    if not isinstance(payload, dict):
        raise OllamaResponseError("response was not an object")
    message = payload.get("message")
    if not isinstance(message, dict):
        raise OllamaResponseError("response did not contain a message")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise OllamaResponseError("response did not contain text")
    return content.strip()


def request_auth() -> tuple[dict[str, str], aiohttp.BasicAuth | None]:
    username = cfg.OLLAMA_BASIC_AUTH_USERNAME
    password = cfg.OLLAMA_BASIC_AUTH_PASSWORD
    if bool(username) != bool(password):
        raise OllamaResponseError("both Basic Auth values must be set")
    if username and cfg.OLLAMA_API_KEY:
        raise OllamaResponseError("choose Basic Auth or Bearer auth, not both")
    if username:
        return {}, aiohttp.BasicAuth(username, password)
    if cfg.OLLAMA_API_KEY:
        return {"Authorization": f"Bearer {cfg.OLLAMA_API_KEY}"}, None
    return {}, None


class OllamaReplies(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        self.cooldowns: dict[tuple[int, int], float] = {}
        self.requests = asyncio.Semaphore(2)

    async def cog_load(self) -> None:
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=cfg.OLLAMA_TIMEOUT_SECONDS)
        )

    async def cog_unload(self) -> None:
        if self.session is not None and not self.session.closed:
            await self.session.close()

    async def _generate(self, prompt: str) -> str:
        if self.session is None or self.session.closed:
            raise OllamaResponseError("client is not available")
        headers, auth = request_auth()
        async with self.session.post(
            f"{cfg.OLLAMA_BASE_URL}/api/chat",
            headers=headers,
            auth=auth,
            json={
                "model": cfg.OLLAMA_MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "stream": False,
                "options": {"num_predict": 256},
            },
        ) as response:
            if response.status != 200:
                raise OllamaResponseError(f"HTTP {response.status}")
            try:
                payload = await response.json()
            except (aiohttp.ContentTypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise OllamaResponseError("invalid JSON response") from exc
        return parse_ollama_response(payload)

    async def _reply(self, message: discord.Message, text: str) -> None:
        await message.reply(
            text,
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        bot_user = self.bot.user
        if bot_user is None or bot_user not in message.mentions:
            return
        if not self.bot.settings.enabled(message.guild.id, "ai"):
            return
        if not cfg.OLLAMA_BASE_URL.startswith(("http://", "https://")):
            return await self._reply(
                message,
                "Qwen replies aren't configured yet. Ask a server admin to set up the private Ollama endpoint.",
            )

        prompt = re.sub(rf"<@!?{bot_user.id}>", "", message.content).strip()
        if not prompt:
            return await self._reply(message, "Mention me with a question and I’ll ask Qwen.")
        if len(prompt) > PROMPT_LIMIT:
            return await self._reply(message, f"Keep the question under {PROMPT_LIMIT} characters.")

        key = (message.guild.id, message.author.id)
        now = time.monotonic()
        wait = self.cooldowns.get(key, 0) - now
        if wait > 0:
            return await self._reply(message, f"Give me {math.ceil(wait)} seconds before asking again.")
        if len(self.cooldowns) > 512:
            self.cooldowns = {user: expiry for user, expiry in self.cooldowns.items() if expiry > now}
        self.cooldowns[key] = now + USER_COOLDOWN

        try:
            async with self.requests:
                async with message.channel.typing():
                    answer = await self._generate(prompt)
        except asyncio.TimeoutError:
            log.warning("Ollama request timed out")
            return await self._reply(message, "Qwen took too long to reply. Try again in a moment.")
        except (aiohttp.ClientError, OllamaResponseError, json.JSONDecodeError) as exc:
            if isinstance(exc, OllamaResponseError):
                log.warning("Ollama response failed: %s", exc)
            else:
                log.warning("Ollama request failed: %s", type(exc).__name__)
            return await self._reply(message, "I couldn't reach Qwen right now. Please try again later.")

        if len(answer) > RESPONSE_LIMIT:
            answer = answer[:RESPONSE_LIMIT - 1].rstrip() + "…"
        await message.reply(
            embed=embed(f"🤖 Castro · {cfg.OLLAMA_MODEL}", answer),
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot):
    await bot.add_cog(OllamaReplies(bot))
