import discord
from discord import app_commands
from discord.ext import commands
from constants import BOT_INVITE, GITHUB_LINK, DUEL_DURATION, DUEL_POINTS

PLAYER_HELP = f"""**Before your match**
`/handle identify <handle>`: link your Codeforces account

**Your tournament match**
`/tournament duel @opponent <rating>`: start it; your opponent presses Accept
`/round problems`: show your match problems again
`/tournament live`: every match running right now

**Anytime**
`/practice`: solo practice in the same format, no rating change
`/profile`: your record and stats
`/match ranklist`: leaderboard

**Format:** 5 problems worth {', '.join(map(str, DUEL_POINTS))} points, {DUEL_DURATION} minutes. \
Only the first player to solve a problem gets its points. Most points wins; \
on equal points, the earlier last solve wins. Submit on Codeforces as usual."""

ORGANISER_HELP = """**Players**
`/handle import <csv>`: link everyone from the registration sheet
`/handle set @user <handle>` / `/handle remove @user`: fix a link

**Matches**
`/tournament admin_duel @p1 @p2 <rating>`: start a match when players can't agree
`/tournament void @player [replay]`: cancel a match, no result; `replay` restarts it with new problems
`/tournament live`: every running match

**Alerts**
Unusually fast solves and Codeforces outages are posted in the log channel.

Admin commands need Manage Server or an organiser role."""

GROUPS = ['handle', 'tournament', 'match', 'round']


class HelpView(discord.ui.View):
    def __init__(self, embeds):
        super().__init__(timeout=300)
        self.embeds = embeds

    @discord.ui.button(label="Players", style=discord.ButtonStyle.primary)
    async def players(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[0])

    @discord.ui.button(label="Organisers", style=discord.ButtonStyle.secondary)
    async def organisers(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[1])

    @discord.ui.button(label="All commands", style=discord.ButtonStyle.secondary)
    async def all_commands(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[2])


class Help(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.client.help_command = None

    def _embed(self, title, text):
        embed = discord.Embed(title=title, description=text, color=discord.Color.dark_magenta())
        embed.set_footer(text="Details on one command: /help <command>, e.g. /help tournament duel")
        embed.add_field(name="Links", value=f"[GitHub]({GITHUB_LINK}) | [Invite]({BOT_INVITE})")
        return embed

    def _all_commands(self):
        # Built from the registered commands, so it never goes out of date
        lines = []
        for name in GROUPS:
            group = self.client.tree.get_command(name)
            if isinstance(group, app_commands.Group):
                lines.append(f"**/{name}**: " + ", ".join(f"`{c.name}`" for c in group.commands))
        singles = [c for c in self.client.tree.get_commands() if not isinstance(c, app_commands.Group)]
        if singles:
            lines.append("**Other**: " + ", ".join(f"`/{c.name}`" for c in singles))
        return "\n".join(lines)

    @app_commands.command(name="help", description="How to use the bot")
    @app_commands.describe(command="A command to explain, e.g. tournament duel")
    async def help(self, interaction: discord.Interaction, command: str = None):
        if command is None:
            embeds = [self._embed("Lockout Bot: players", PLAYER_HELP),
                      self._embed("Lockout Bot: organisers", ORGANISER_HELP),
                      self._embed("Lockout Bot: all commands", self._all_commands())]
            return await interaction.response.send_message(embed=embeds[0], view=HelpView(embeds))

        parts = command.strip().lstrip('/').split()
        cmd = self.client.tree.get_command(parts[0]) if parts else None
        if isinstance(cmd, app_commands.Group) and len(parts) > 1:
            cmd = cmd.get_command(parts[1])
        if cmd is None:
            return await interaction.response.send_message(f"No command `{command}`. Try `/help` for the list.", ephemeral=True)

        # discord.py fills in "…" when no description was written
        desc = lambda text: "" if not text or text == "…" else text
        embed = discord.Embed(title=f"/{cmd.qualified_name}", description=desc(cmd.description),
                              color=discord.Color.blue())
        if isinstance(cmd, app_commands.Group):
            embed.add_field(name="Subcommands", value="\n".join(f"`{c.name}`: {desc(c.description)}" for c in cmd.commands)[:1024])
        elif cmd.parameters:
            embed.add_field(name="Options", value="\n".join(
                f"`{p.display_name}`{'' if p.required else ' (optional)'}: {desc(p.description)}" for p in cmd.parameters)[:1024])
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(client):
    await client.add_cog(Help(client))
