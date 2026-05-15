import asyncio
import discord
import random
import string

from discord import Embed, Color, app_commands
from discord.ext import commands
from operator import itemgetter

from data import dbconn
from utils import cf_api, paginator, discord_
from constants import BOT_INVITE, GITHUB_LINK, SERVER_INVITE, ADMIN_PRIVILEGE_ROLES

HANDLE_IDENTIFY_WAIT_TIME = 60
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

    @app_commands.command(name="identify", description="Set your own Codeforces handle")
    @app_commands.checks.cooldown(1, HANDLE_IDENTIFY_WAIT_TIME)
    async def identify(self, interaction: discord.Interaction, handle: str):
        if self.db.get_handle(interaction.guild.id, interaction.user.id):
            await interaction.response.send_message("Handle already set. Contact admin to change.", ephemeral=True)
            return

        await interaction.response.defer()
        data = await self.cf.check_handle(handle)
        if not data[0]:
            await interaction.followup.send(data[1])
            return

        res = ''.join(random.choices(string.ascii_uppercase + string.digits, k=15))
        await interaction.followup.send(f"Change your first name on CF to `{res}` within {HANDLE_IDENTIFY_WAIT_TIME}s. [Settings](https://codeforces.com/settings/social)")
        
        await asyncio.sleep(HANDLE_IDENTIFY_WAIT_TIME)

        if res != await self.cf.get_first_name(handle):
            await interaction.followup.send(f"Verification failed for {interaction.user.mention}.")
            return

        data = data[1]
        rating = data.get('rating', 0)
        rank = data.get('rank', 'unrated')
        self.db.add_handle(interaction.guild.id, interaction.user.id, data['handle'], rating)
        self.db.add_rated_user(interaction.guild.id, interaction.user.id)
        
        await interaction.followup.send(f"Handle verified! Welcome, {interaction.user.mention}.")

async def setup(client):
    await client.add_cog(Handle(client))