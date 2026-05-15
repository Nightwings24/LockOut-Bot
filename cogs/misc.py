import discord
import time
import os

from discord import app_commands
from discord.ext import commands
from humanfriendly import format_timespan as timeez
from psutil import Process, virtual_memory

from utils import tasks
from data import dbconn
from constants import OWNERS, SERVER_INVITE, BOT_INVITE, GITHUB_LINK


class Misc(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.db = dbconn.DbConn()
        self.uptime = int(time.time())

    # --- OWNER ONLY COMMANDS ---
    # We keep these as prefix commands or "hidden" slash commands 
    # to avoid cluttering the public slash menu.
    
    @commands.command(name="updateratings", hidden=True)
    async def updateratings(self, ctx):
        if ctx.author.id not in OWNERS: return
        await ctx.send(embed=discord.Embed(description="Updating ratings...", color=discord.Color.green()))
        await tasks.update_ratings(self.client)
        await ctx.send(embed=discord.Embed(description="Ratings updated", color=discord.Color.green()))

    @commands.command(name="update_db", hidden=True)
    async def updatedb(self, ctx):
        if ctx.author.id not in OWNERS: return
        await ctx.send(embed=discord.Embed(description="Updating problemset...", color=discord.Color.green()))
        await tasks.update_problemset(self.client)
        await ctx.send(embed=discord.Embed(description="Problemset updated", color=discord.Color.green()))

    @commands.command(name="backup", hidden=True)
    async def backup(self, ctx):
        if ctx.author.id not in OWNERS: return
        await ctx.send(embed=discord.Embed(description="Taking backup...", color=discord.Color.green()))
        await tasks.create_backup(self.client)
        await ctx.send(embed=discord.Embed(description="Backup taken", color=discord.Color.green()))

    @commands.command(name="scrape_", hidden=True)
    async def scrape_(self, ctx):
        if ctx.author.id not in OWNERS: return
        await ctx.send(embed=discord.Embed(description="Scraping problem author list...", color=discord.Color.green()))
        await tasks.scrape_authors(self.client)
        await ctx.send(embed=discord.Embed(description="Done", color=discord.Color.green()))

    # --- PUBLIC SLASH COMMANDS ---

    @app_commands.command(name="botinfo", description="View technical stats and information about the Lockout Bot")
    async def botinfo(self, interaction: discord.Interaction):
        # We use defer because DB counts on large tables can occasionally be slow
        await interaction.response.defer()
        
        handles = self.db.get_count('handles')
        matches = self.db.get_count('finished') 
        rounds = self.db.get_count('finished_rounds')
        guilds = len(self.client.guilds)
        uptime_ = int(time.time()) - self.uptime

        # Process stats
        proc = Process()
        with proc.oneshot():
            mem_total = virtual_memory().total / (1024 ** 3)
            mem_of_total = proc.memory_percent()
            mem_usage = mem_total * (mem_of_total / 100)

        embed = discord.Embed(
            description="A discord bot to compete with others on codeforces in a Lockout format. Built for the competitive programming community.",
            color=discord.Color.magenta()
        )
        
        # Updated avatar_url to display_avatar.url for discord.py 2.0
        embed.set_author(name="Bot Stats", icon_url=self.client.user.display_avatar.url)
        embed.set_thumbnail(url=self.client.user.display_avatar.url)

        embed.add_field(name="👤 Handles Set", value=f"**{handles}**", inline=True)
        embed.add_field(name="⚔️ Matches", value=f"**{matches}**", inline=True)
        embed.add_field(name="🎯 Rounds", value=f"**{rounds}**", inline=True)
        embed.add_field(name="🌐 Servers", value=f"**{guilds}**", inline=True)
        embed.add_field(name="⏳ Uptime", value=f"**{timeez(uptime_)}**", inline=True)
        embed.add_field(name="🖥️ Memory", value=f"{int(mem_usage * 1024)} MB / {mem_total:,.0f} GB", inline=True)
        
        embed.add_field(name="Links", value=f"[GitHub]({GITHUB_LINK}) | [Invite]({BOT_INVITE}) | [Support]({SERVER_INVITE})", inline=False)
        
        await interaction.followup.send(embed=embed)


async def setup(client):
    await client.add_cog(Misc(client))