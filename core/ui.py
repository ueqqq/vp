"""Shared UI helpers — consistent Cuba-themed embeds, replies, and permission checks."""

from __future__ import annotations

import discord
from discord import app_commands

from core import config as cfg
from core.schema import Identity, resolve_color


def embed(
    title: str | None = None,
    description: str | None = None,
    color: int = cfg.BLUE,
) -> discord.Embed:
    """Create a shared command embed with a consistent version footer."""
    em = discord.Embed(title=title, description=description, color=color)
    em.set_footer(text=f"Castro v{cfg.VERSION}")
    return em


def success(title: str, description: str | None = None) -> discord.Embed:
    return embed(f"✅ {title}", description, cfg.GREEN)


def error(title: str, description: str | None = None) -> discord.Embed:
    return embed(f"❌ {title}", description, cfg.RED)


def info(title: str, description: str | None = None) -> discord.Embed:
    return embed(title, description, cfg.BLUE)


def ok_es(title: str, description: str | None = None) -> discord.Embed:
    """Success embed with a light Cuban touch for bilingual flows."""
    return embed(f"✅ {title}", description, cfg.GREEN)


class ModuleDisabled(app_commands.CheckFailure):
    """Raised when a command's feature has been switched off in /castro settings."""


_settings = None


def bind(settings) -> None:
    """Called once at startup so any embed helper can look up a server's name, flag and colors."""
    global _settings
    _settings = settings


def ident(guild_id: int | None = None) -> Identity:
    if _settings is None or not guild_id:
        primary, accent = resolve_color("bandera", "")
        return Identity(cfg.NATION_NAME, cfg.NATION_FLAG, "", primary, accent)
    return _settings.identity(guild_id)


def nation(title: str, description: str | None = None, guild_id: int | None = None) -> discord.Embed:
    """Standard nation-branded embed (accent color, flag, footer), using the server's own settings."""
    i = ident(guild_id)
    em = embed(f"{i.flag} {title}", description, i.accent)
    foot = f"{i.name} · Castro v{cfg.VERSION}"
    if i.motto:
        foot = f"{i.motto} · {foot}"
    em.set_footer(text=foot[:2048])
    return em


def stamp(ts: float | None, style: str = "R") -> str:
    """Discord relative timestamp ('5 minutes ago')."""
    return f"<t:{int(ts)}:{style}>" if ts else "never"


def bar(done: int, total: int, width: int = 18) -> str:
    total = max(total, 1)
    filled = round(width * min(max(done, 0), total) / total)
    return "█" * filled + "░" * (width - filled)


async def reply(interaction: discord.Interaction, *args, **kwargs) -> None:
    """Respond or follow up, whichever is still allowed. Defaults to ephemeral."""
    kwargs.setdefault("ephemeral", True)
    if interaction.response.is_done():
        await interaction.followup.send(*args, **kwargs)
    else:
        await interaction.response.send_message(*args, **kwargs)


async def reply_ok(interaction: discord.Interaction, message: str) -> None:
    await reply(interaction, embed=success("Done", message))


async def reply_err(interaction: discord.Interaction, message: str) -> None:
    await reply(interaction, embed=error("Error", message))


# ── permission decorators ─────────────────────────────────────────────────────

def admin_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not interaction.client.settings.is_admin(interaction.user):
            await reply(interaction, embed=error("Sin permiso", "Solo administradores. · Administrators only."))
            return False
        return True
    return app_commands.check(predicate)


def leadership_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not interaction.client.settings.is_leadership(interaction.user):
            await reply(interaction, embed=error(
                "Sin permiso",
                "Solo liderazgo o administradores. · Leadership or administrators only.",
            ))
            return False
        return True
    return app_commands.check(predicate)


def staff_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if not interaction.client.settings.is_staff(interaction.user):
            await reply(interaction, embed=error(
                "Sin permiso",
                "Solo staff, liderazgo o administradores. · Staff, leadership or administrators only.",
            ))
            return False
        return True
    return app_commands.check(predicate)
