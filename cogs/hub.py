"""The command hub panel, /help, and the official Cuba welcome message for new members."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from core import config as cfg
from core.schema import render_template
from core.ui import embed, ident, reply


HELP_PAGES = {
    "start": (
        "Getting started",
        "A quick guide for **{nation}**. Most replies are private so channels stay tidy.\n\n"
        "`/help` — open this menu\n"
        "`/language` — choose English or Español\n"
        "`/nation view` — explore the nation directory",
    ),
    "community": (
        "Community",
        "`/profile view` · view a profile\n"
        "`/profile edit` · update your bio or town\n"
        "`/roster` · browse citizens\n"
        "`/link` · link your Minecraft username\n"
        "`/myvotes` · see your vote claims\n"
        "`/leaderboard` · top vote claimers\n"
        "`/event upcoming` · browse events and RSVP\n"
        "Mention Castro with a question · ask the server admin to enable AI replies\n"
        "`/quote today` · today's quote\n"
        "`/cuba` · facts, slang, food, music, and daily word\n"
        "`/funfact` · a quick fact\n"
        "`/play` · `/queue` · `/skip` · `/nowplaying` · `/pause` · `/resume` · `/stop` · `/leave`",
    ),
    "government": (
        "Government & diplomacy",
        "Everyone: `/decree list` · `/decree view` · `/poll results` · `/treaty list` · `/treaty view`\n\n"
        "Leadership: `/decree publish` · `/decree repeal` · `/poll create` · `/poll close` · "
        "`/treaty add` · `/treaty update` · `/profile fix` · `/nation edit` · manage towns, government, and relations.\n\n"
        "Polls use the buttons on the poll post. If a Citizen role is configured, only citizens can vote.",
    ),
    "support": (
        "Applications & support",
        "Use the buttons on the welcome or support panels to request citizenship, apply as an ally, "
        "or open a private support ticket.\n\n"
        "Staff can review applications and close tickets from their controls. Ask leadership if you "
        "can't find the panels.",
    ),
    "staff": (
        "Staff & server admins",
        "Staff: `/quote add` · `/quote remove` · `/quote list` · `/quote post`\n\n"
        "Admins: `/castro status` · `/castro settings` · `/castro setchannel` · `/castro setrole` · "
        "`/castro panel` · `/castro preview` · `/castro sync`\n\n"
        "Vote tracker: `/voteparty setup` · `/voteparty status` · `/voteparty forceupdate` · "
        "`/voteparty setremaining` · `/voteparty rebase`",
    ),
}


def help_embed(guild_id: int | None = None, category: str = "start") -> discord.Embed:
    i = ident(guild_id)
    title, description = HELP_PAGES[category]
    em = embed(f"{i.flag} Castro · {title}", description.format(nation=i.name), i.primary)
    footer = f"{i.name} · Help menu · Castro v{cfg.VERSION}"
    if i.motto:
        footer = f"{i.motto} · {footer}"
    em.set_footer(text=footer[:2048])
    return em


class HelpView(discord.ui.View):
    def __init__(self, owner_id: int):
        super().__init__(timeout=300)
        self.owner_id = owner_id
        selector = discord.ui.Select(
            placeholder="Choose a command category",
            options=[
                discord.SelectOption(label="Getting started", value="start", emoji="👋"),
                discord.SelectOption(label="Community", value="community", emoji="🌎"),
                discord.SelectOption(label="Government & diplomacy", value="government", emoji="🏛️"),
                discord.SelectOption(label="Applications & support", value="support", emoji="🎫"),
                discord.SelectOption(label="Staff & admins", value="staff", emoji="⚙️"),
            ],
        )
        self.selector = selector
        selector.callback = self.select_category
        self.add_item(selector)

    async def select_category(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message(
                "Only the person who opened this help menu can use it.", ephemeral=True
            )
        await interaction.response.edit_message(
            embed=help_embed(interaction.guild_id, self.selector.values[0]),
            view=self,
        )


class HubView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for label, url in cfg.LINKS.items():
            self.add_item(discord.ui.Button(label=label, url=url, style=discord.ButtonStyle.link))

    @discord.ui.button(label="Help", emoji="❓", style=discord.ButtonStyle.primary, custom_id="castro:hub:help")
    async def help(self, interaction: discord.Interaction, button: discord.ui.Button):
        await reply(
            interaction,
            embed=help_embed(interaction.guild_id),
            view=HelpView(interaction.user.id),
        )

    @discord.ui.button(label="Nation directory", style=discord.ButtonStyle.primary, custom_id="castro:hub:directory")
    async def directory(self, interaction: discord.Interaction, button: discord.ui.Button):
        await reply(interaction, embed=interaction.client.get_cog("Nation").overview_embed(interaction.guild_id))

    @discord.ui.button(label="Citizenship", style=discord.ButtonStyle.success, custom_id="castro:hub:citizenship")
    async def citizenship(self, interaction: discord.Interaction, button: discord.ui.Button):
        from cogs.applications import ApplicationModal
        await interaction.response.send_modal(ApplicationModal("citizenship"))


class WelcomeView(discord.ui.View):
    """Buttons under the official welcome message."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Request Citizenship", emoji="🇨🇺", style=discord.ButtonStyle.success,
                       custom_id="castro:welcome:citizen")
    async def citizen(self, interaction: discord.Interaction, button: discord.ui.Button):
        from cogs.applications import ApplicationModal
        await interaction.response.send_modal(ApplicationModal("citizenship"))

    @discord.ui.button(label="Open Ticket", emoji="🎫", style=discord.ButtonStyle.primary,
                       custom_id="castro:welcome:ticket")
    async def ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        from cogs.support import TicketModal
        await interaction.response.send_modal(TicketModal())

    @discord.ui.button(label="Foreign Affairs", emoji="🕊️", style=discord.ButtonStyle.secondary,
                       custom_id="castro:welcome:diplomacy")
    async def diplomacy(self, interaction: discord.Interaction, button: discord.ui.Button):
        i = ident(interaction.guild_id)
        await reply(
            interaction,
            embed=embed(
                f"{i.flag} Foreign Affairs · Asuntos Exteriores",
                "Diplomats: open a **ticket** or contact leadership in the Foreign Affairs channel.\n"
                "Also use the Nation Support panel.\n\n"
                "Diplomáticos: abran un **ticket** o contacten al liderazgo en el canal de Asuntos Exteriores.",
                i.primary,
            ),
        )


def build_welcome_embed(member: discord.Member, settings) -> discord.Embed:
    """The welcome message. Title and body are templates editable in /castro settings."""
    gid = member.guild.id
    i = ident(gid)
    values = dict(name=member.display_name, mention=member.mention, nation=i.name, flag=i.flag, server=member.guild.name)
    em = discord.Embed(
        title=render_template(settings.get(gid, "welcome_title"), **values),
        description=render_template(settings.get(gid, "welcome_message"), **values),
        color=i.accent,
    )
    em.add_field(name="Citizenship", value="Button below · ⁠role-request", inline=True)
    em.add_field(name="Support", value="Open a ticket · ⁠tickets", inline=True)
    em.add_field(name="Diplomacy", value="Foreign Affairs · ⁠foreign-affairs", inline=True)
    em.set_thumbnail(url=member.display_avatar.url)
    em.set_footer(text=f"Member #{member.guild.member_count} · {i.name}")
    return em


class Hub(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(HubView())
        self.bot.add_view(WelcomeView())

    async def post_panel(self, channel: discord.abc.Messageable) -> None:
        i = ident(getattr(getattr(channel, "guild", None), "id", None))
        desc = (
            f"Centro de comandos de **{i.name}**.\n"
            "Use `/help` for tools, citizenship, culture and more.\n"
            "Results are private by default so the chat stays clean."
        )
        if i.motto:
            desc = f"*{i.motto}*\n\n{desc}"
        await channel.send(
            embed=embed(f"{i.flag} Castro — Command Hub", desc, i.primary),
            view=HubView(),
        )

    @app_commands.command(name="help", description="See what Castro can do")
    async def help_cmd(self, interaction: discord.Interaction):
        await reply(
            interaction,
            embed=help_embed(interaction.guild_id),
            view=HelpView(interaction.user.id),
        )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot:
            return
        if not self.bot.settings.enabled(member.guild.id, "welcome"):
            return
        channel = self.bot.settings.channel(member.guild, "welcome")
        if channel is None:
            return
        try:
            await channel.send(
                content=member.mention,
                embed=build_welcome_embed(member, self.bot.settings),
                view=WelcomeView(),
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(Hub(bot))
