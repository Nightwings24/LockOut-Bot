import csv
import io
import discord

from discord import Embed, Color, app_commands
from discord.ext import commands
from operator import itemgetter

from data import dbconn
from utils import cf_api, paginator, discord_
from constants import BOT_INVITE, GITHUB_LINK, SERVER_INVITE, ADMIN_PRIVILEGE_ROLES

HANDLE_IDENTIFY_COOLDOWN = 10
HANDLES_PER_PAGE = 15

cf_colors = {
    'unrated': 0x000000,
    'newbie': 0x808080,
    'pupil': 0x008000,
    'specialist': 0x03a89e,
    'expert': 0x0000ff,
    'candidate master': 0xaa00aa,
    'master': 0xff8c00,
    'international master': 0xf57500,
    'grandmaster': 0xff3030,
    'international grandmaster': 0xff0000,
    'legendary grandmaster': 0xcc0000
}

# Inheriting from GroupCog makes this entire file a /handle ... group
class Handle(commands.GroupCog, name="handle"):
    def __init__(self, client):
        self.client = client
        self.db = dbconn.DbConn()
        self.cf = cf_api.CodeforcesAPI()
        super().__init__()

    def handle_owner(self, guild_id, handle):
        """Discord ID of the member already linked to this Codeforces handle, or None."""
        for row in self.db.get_all_handles(guild_id):
            if row[2].lower() == handle.lower():
                return row[1]
        return None

    async def find_member(self, guild, name):
        """Match a username, @username, old-style name#1234 or user ID from a form to a server member."""
        name = name.strip().lstrip('@')
        if '#' in name:
            name = name.split('#')[0]
        if not name:
            return None
        if name.isdigit():
            try:
                return await guild.fetch_member(int(name))
            except discord.HTTPException:
                return None
        # Searching by name prefix works without the privileged Server Members intent
        candidates = await guild.query_members(query=name, limit=10)
        lowered = name.lower()
        exact = [m for m in candidates if m.name.lower() == lowered]
        if not exact:
            exact = [m for m in candidates if lowered in {(m.global_name or '').lower(), m.display_name.lower()}]
        return exact[0] if len(exact) == 1 else None

    @app_commands.command(name="set", description="Set someone's handle (Admin only)")
    @app_commands.describe(member="The Discord member", handle="Codeforces handle")
    @app_commands.default_permissions(manage_guild=True)
    async def set_handle(self, interaction: discord.Interaction, member: discord.Member, handle: str):
        if not discord_.has_admin_privilege(interaction):
            await interaction.response.send_message(f"You require admin privileges to use this command.", ephemeral=True)
            return

        await interaction.response.defer() # CF API takes time
        data = await self.cf.check_handle(handle)
        if not data[0]:
            await interaction.followup.send(data[1])
            return

        handle = data[1]['handle']
        if self.db.get_handle(interaction.guild.id, member.id):
            await interaction.followup.send(f"Handle for {member.mention} is already set.")
            return
        owner = self.handle_owner(interaction.guild.id, handle)
        if owner:
            await interaction.followup.send(f"`{handle}` is already linked to <@{owner}>. Remove it first with `/handle remove`.")
            return

        data = data[1]
        rating = data.get('rating', 0)
        rank = data.get('rank', 'unrated')
        
        self.db.add_handle(interaction.guild.id, member.id, handle, rating)
        self.db.add_rated_user(interaction.guild.id, member.id)
        
        embed = discord.Embed(
            description=f'Handle for {member.mention} successfully set to [{handle}](https://codeforces.com/profile/{handle})',
            color=Color(cf_colors[rank.lower()]))
        embed.add_field(name='Rank', value=f'{rank}', inline=True)
        embed.add_field(name='Rating', value=f'{rating}', inline=True)
        embed.set_thumbnail(url=f"{data['titlePhoto']}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="remove", description="Remove someone's handle (Admin only)")
    @app_commands.default_permissions(manage_guild=True)
    async def remove_handle(self, interaction: discord.Interaction, member: discord.Member):
        if not discord_.has_admin_privilege(interaction):
            await interaction.response.send_message("Missing permissions.", ephemeral=True)
            return

        if not self.db.get_handle(interaction.guild.id, member.id):
            await interaction.response.send_message(f"Handle for {member.mention} not set.", ephemeral=True)
            return

        self.db.remove_handle(interaction.guild.id, member.id)
        await interaction.response.send_message(embed=Embed(description=f"Removed handle for {member.mention}", color=Color.green()))

    @app_commands.command(name="get", description="Get someone's handle")
    async def get_handle(self, interaction: discord.Interaction, member: discord.Member):
        handle = self.db.get_handle(interaction.guild.id, member.id)
        if not handle:
            await interaction.response.send_message(f"Handle for {member.mention} is not set.", ephemeral=True)
            return

        await interaction.response.defer()
        data = await self.cf.check_handle(handle)
        if not data[0]:
            await interaction.followup.send(data[1])
            return

        data = data[1]
        rating = data.get('rating', 0)
        rank = data.get('rank', 'unrated')
        
        embed = discord.Embed(
            description=f'Handle for {member.mention} is [{handle}](https://codeforces.com/profile/{handle})',
            color=Color(cf_colors[rank.lower()]))
        embed.add_field(name='Rank', value=f'{rank}', inline=True)
        embed.add_field(name='Rating', value=f'{rating}', inline=True)
        embed.set_thumbnail(url=f"{data['titlePhoto']}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="list", description="Get handle list of the server")
    async def list_handles(self, interaction: discord.Interaction):
        await interaction.response.defer()
        data = self.db.get_all_handles(interaction.guild.id)
        if not data:
            await interaction.followup.send("No handles set yet.")
            return
        
        # This part remains similar but uses followup due to defer
        data1 = []
        for x in data:
            try:
                member = await interaction.guild.fetch_member(int(x[1]))
                data1.append([member.name, x[2], x[3]])
            except: pass
        
        sorted_data = sorted(data1, key=itemgetter(2), reverse=True)
        formatted_data = [[x[0], x[1], str(x[2])] for x in sorted_data]
        
        # Paginator might need a small tweak to work with interactions
        await paginator.Paginator(formatted_data, ["User", "Handle", "Rating"], "Handle List", HANDLES_PER_PAGE).paginate(interaction, self.client)

    @app_commands.command(name="identify", description="Link your Codeforces handle")
    @app_commands.describe(handle="Your Codeforces handle")
    @app_commands.checks.cooldown(1, HANDLE_IDENTIFY_COOLDOWN)
    async def identify(self, interaction: discord.Interaction, handle: str):
        # No ownership check: players are trusted, organisers fix mistakes with /handle remove and /handle set
        if self.db.get_handle(interaction.guild.id, interaction.user.id):
            await interaction.response.send_message("Your handle is already set. Ask an organiser to change it.", ephemeral=True)
            return

        await interaction.response.defer()
        data = await self.cf.check_handle(handle)
        if not data[0]:
            await interaction.followup.send(data[1])
            return

        data = data[1]
        handle = data['handle']
        owner = self.handle_owner(interaction.guild.id, handle)
        if owner:
            await interaction.followup.send(f"`{handle}` is already linked to <@{owner}>. If that's wrong, ask an organiser.")
            return

        rating = data.get('rating', 0)
        rank = data.get('rank', 'unrated')
        self.db.add_handle(interaction.guild.id, interaction.user.id, handle, rating)
        self.db.add_rated_user(interaction.guild.id, interaction.user.id)

        embed = discord.Embed(
            description=f'{interaction.user.mention} is now linked to [{handle}](https://codeforces.com/profile/{handle})',
            color=Color(cf_colors.get(rank.lower(), 0)))
        embed.add_field(name='Rank', value=f'{rank}', inline=True)
        embed.add_field(name='Rating', value=f'{rating}', inline=True)
        embed.set_thumbnail(url=f"{data['titlePhoto']}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="import", description="Link handles from a CSV export of the registration form (Admin only)")
    @app_commands.describe(file="CSV file, e.g. the Google Form responses downloaded as .csv",
                           discord_column="Header of the Discord username column (detected if left empty)",
                           handle_column="Header of the Codeforces handle column (detected if left empty)")
    @app_commands.default_permissions(manage_guild=True)
    async def import_handles(self, interaction: discord.Interaction, file: discord.Attachment,
                             discord_column: str = None, handle_column: str = None):
        if not discord_.has_admin_privilege(interaction):
            await interaction.response.send_message("You require admin privileges to use this command.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)

        try:
            rows = list(csv.reader(io.StringIO((await file.read()).decode('utf-8-sig'))))
        except (UnicodeDecodeError, csv.Error):
            await interaction.followup.send("Could not read that file. Upload the responses as a .csv file.")
            return
        if len(rows) < 2:
            await interaction.followup.send("The file has no responses.")
            return

        header = [h.strip() for h in rows[0]]

        def pick(given, keywords):
            if given:
                return next((i for i, h in enumerate(header) if h.lower() == given.strip().lower()), None)
            matches = [i for i, h in enumerate(header) if any(k in h.lower() for k in keywords)]
            return matches[0] if len(matches) == 1 else None

        d_col = pick(discord_column, ["discord"])
        h_col = pick(handle_column, ["codeforces", "handle", "cf "])
        if d_col is None or h_col is None:
            await interaction.followup.send(
                "Could not tell which columns hold the Discord username and the Codeforces handle. "
                "Run the command again with `discord_column` and `handle_column` set to the exact headers.\n"
                f"Headers in the file: {', '.join(f'`{h}`' for h in header)}")
            return

        entries = []
        for row in rows[1:]:
            if len(row) <= max(d_col, h_col):
                continue
            name, handle = row[d_col].strip(), row[h_col].strip()
            # Accept profile links as well as plain handles
            handle = handle.rstrip('/').split('/')[-1] if 'codeforces.com' in handle else handle
            if name and handle:
                entries.append((name, handle))

        lookup = await self.cf.get_users([h for _, h in entries])
        if not lookup[0]:
            await interaction.followup.send(f"Codeforces API error: {lookup[1]}. Try again in a minute.")
            return
        cf_users = lookup[1]

        linked, problems, already = [], [], 0
        for name, handle in entries:
            user = cf_users.get(handle.lower())
            if not user:
                problems.append(f"{name}: Codeforces handle `{handle}` not found")
                continue
            member = await self.find_member(interaction.guild, name)
            if not member:
                problems.append(f"{name}: no single server member with that name (not joined yet, or a typo)")
                continue
            current = self.db.get_handle(interaction.guild.id, member.id)
            if current:
                if current.lower() != user['handle'].lower():
                    problems.append(f"{name}: already linked to `{current}`, form says `{user['handle']}`")
                else:
                    already += 1
                continue
            owner = self.handle_owner(interaction.guild.id, user['handle'])
            if owner:
                problems.append(f"{name}: `{user['handle']}` is already linked to another member (<@{owner}>)")
                continue
            self.db.add_handle(interaction.guild.id, member.id, user['handle'], user.get('rating', 0))
            self.db.add_rated_user(interaction.guild.id, member.id)
            linked.append(f"{member.name} -> {user['handle']}")

        summary = f"Linked **{len(linked)}** of {len(entries)} responses."
        if already:
            summary += f" {already} were already linked."
        if problems:
            summary += f" **{len(problems)}** need attention; link those with `/handle set`."
        report = "Linked:\n" + "\n".join(linked or ["(none)"]) + "\n\nNeeds attention:\n" + "\n".join(problems or ["(none)"])
        await interaction.followup.send(summary, file=discord.File(io.BytesIO(report.encode()), filename="handle_import_report.txt"))


async def setup(client):
    await client.add_cog(Handle(client))