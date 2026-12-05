"""Native Discord scheduled events for nation activities."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from core.ui import embed, reply


def parse_start_time(raw: str, now: datetime | None = None) -> datetime:
    """Parse an ISO-8601 datetime with an explicit timezone and return UTC."""
    try:
        start = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Use ISO-8601, e.g. `YYYY-MM-DDTHH:MM-06:00`.") from exc
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("Include a timezone offset, e.g. `-06:00` or `Z`.")
    start = start.astimezone(timezone.utc)
    if start <= (now or datetime.now(timezone.utc)):
        raise ValueError("The event must start in the future.")
    return start


class Events(commands.Cog):
    event = app_commands.Group(
        name="event",
        description="Schedule and find nation events",
        guild_only=True,
    )

    @event.command(name="create", description="Create a Discord event with RSVP")
    @app_commands.checks.has_permissions(create_events=True)
    @app_commands.describe(
        name="Event title",
        start_at="ISO-8601 date/time with offset, e.g. YYYY-MM-DDTHH:MM-06:00 or ...Z",
        location="Where it takes place (game server, event channel, or other location)",
        duration_minutes="How long it lasts, from 15 minutes to 24 hours",
        description="Optional details for attendees",
    )
    async def create(
        self,
        interaction: discord.Interaction,
        name: app_commands.Range[str, 1, 100],
        start_at: str,
        location: app_commands.Range[str, 1, 100],
        duration_minutes: app_commands.Range[int, 15, 1440] = 60,
        description: app_commands.Range[str, 1, 1000] | None = None,
    ) -> None:
        name, location = name.strip(), location.strip()
        if not name or not location:
            return await reply(interaction, "❌ Give the event a title and a location.")
        try:
            start = parse_start_time(start_at)
        except ValueError as exc:
            return await reply(interaction, f"❌ {exc}")

        guild = interaction.guild
        if guild is None:
            return await reply(interaction, "❌ Events can only be created in a server.")
        try:
            scheduled = await guild.create_scheduled_event(
                name=name,
                start_time=start,
                end_time=start + timedelta(minutes=duration_minutes),
                entity_type=discord.EntityType.external,
                privacy_level=discord.PrivacyLevel.guild_only,
                location=location,
                description=description.strip() if description and description.strip() else None,
                reason=f"Created by {interaction.user} with /event create",
            )
        except discord.Forbidden:
            return await reply(interaction, "❌ I need the **Create Events** permission to schedule this.")
        except discord.HTTPException:
            return await reply(interaction, "❌ Discord couldn't create that event. Check the details and try again.")

        url = f"https://discord.com/events/{guild.id}/{scheduled.id}"
        await reply(interaction, embed=embed(
            "✅ Event scheduled",
            f"[**{scheduled.name}**]({url})\n"
            f"Starts <t:{int(start.timestamp())}:F> · <t:{int(start.timestamp())}:R>\n"
            f"Location: **{location}**",
        ))

    @event.command(name="upcoming", description="List upcoming nation events")
    async def upcoming(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return await reply(interaction, "❌ Events can only be viewed in a server.")
        try:
            events = await guild.fetch_scheduled_events(with_counts=True)
        except discord.HTTPException:
            return await reply(interaction, "❌ I couldn't load this server's events. Try again shortly.")

        now = datetime.now(timezone.utc)
        upcoming = sorted(
            (
                item for item in events
                if item.status == discord.EventStatus.scheduled and item.start_time >= now
            ),
            key=lambda item: item.start_time,
        )[:10]
        if not upcoming:
            return await reply(interaction, "No upcoming events are scheduled.")

        rows = []
        for item in upcoming:
            url = f"https://discord.com/events/{guild.id}/{item.id}"
            rsvps = f" · {item.user_count} interested" if item.user_count is not None else ""
            rows.append(f"• [**{item.name}**]({url}) — <t:{int(item.start_time.timestamp())}:F>{rsvps}")
        await reply(interaction, embed=embed("📅 Upcoming nation events", "\n".join(rows)))


async def setup(bot):
    await bot.add_cog(Events(bot))
