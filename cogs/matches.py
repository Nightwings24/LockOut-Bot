import asyncio
import matplotlib.pyplot as plt
import os
import discord
import time

from discord import Embed, Color, File, app_commands
from discord.ext import commands
from operator import itemgetter
from io import BytesIO

from data import dbconn
from utils import cf_api, paginator, discord_, codeforces, updation, elo
from constants import BOT_INVITE, GITHUB_LINK, SERVER_INVITE, LOWER_RATING, UPPER_RATING, MATCH_DURATION

# Constants specific to formatting (Adjust if needed based on your constants.py)
ONGOING_PER_PAGE = 10
RECENT_PER_PAGE = 5

async def plot_graph(interaction: discord.Interaction, data, handle):
    x_axis, y_axis = [], []
    for i in range(0, len(data)):
        x_axis.append(i+1)
        y_axis.append(data[i])
    ends = [-100000, 1300, 1400, 1500, 1600, 1700, 1750, 1800, 1850, 1900, 100000]
    colors = ['#CCCCCC', '#77FF77', '#77DDBB', '#AAAAFF', '#FF88FF', '#FFCC88', '#FFBB55', '#FF7777', '#FF3333', '#AA0000']
    plt.plot(x_axis, y_axis, linestyle='-', marker='o', markersize=3, markerfacecolor='white', markeredgewidth=0.5)
    ymin, ymax = plt.gca().get_ylim()
    bgcolor = plt.gca().get_facecolor()
    for i in range(1, 11):
        plt.axhspan(ends[i - 1], ends[i], facecolor=colors[i - 1], alpha=0.8, edgecolor=bgcolor, linewidth=0.5)
    locs, labels = plt.xticks()
    for loc in locs:
        plt.axvline(loc, color=bgcolor, linewidth=0.5)
    plt.ylim(min(1250, ymin-100), max(ymax + 100, 1650))
    plt.legend([f"{handle} ({y_axis[-1]})"], loc='upper left')

    filename = f"{interaction.id}.png"
    plt.savefig(filename)
    with open(filename, 'rb') as file:
        discord_file = File(BytesIO(file.read()), filename='plot.png')
    os.remove(filename)
    plt.clf()
    plt.close()
    
    embed = Embed(title=f"Match rating for {handle}", color=Color.blue())
    embed.set_image(url="attachment://plot.png")
    embed.set_footer(text=f"Requested by {interaction.user}", icon_url=interaction.user.display_avatar.url)
    await interaction.followup.send(embed=embed, file=discord_file)


class Matches(commands.GroupCog, name="match"):
    def __init__(self, client):
        self.client = client
        self.db = dbconn.DbConn()
        self.cf = cf_api.CodeforcesAPI()
        super().__init__()

    # --- Utility: Help Menu ---
    def make_match_embed(self, interaction: discord.Interaction):
        desc = "Information about Matches related commands! **[use /match <command>]**\n\n"
        group = self.client.tree.get_command('match')
        if group:
            for cmd in group.commands:
                desc += f"`/{group.name} {cmd.name}`: **{cmd.description}**\n"
        embed = discord.Embed(description=desc, color=discord.Color.dark_magenta())
        embed.set_author(name="Lockout matches help", icon_url=self.client.user.display_avatar.url)
        embed.add_field(name="Resources", value=f"[GitHub]({GITHUB_LINK}) | [Invite]({BOT_INVITE}) | [Server]({SERVER_INVITE})")
        return embed

    @app_commands.command(name="help", description="Show help for match commands")
    async def match_help(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=self.make_match_embed(interaction))

    # --- Setup & Challenge Commands ---
    @app_commands.command(name="challenge", description="Challenge someone to a match")
    @app_commands.describe(member="The user to challenge", rating="Base rating (800-3200)", duration="Minutes (5-180)")
    async def challenge(self, interaction: discord.Interaction, member: discord.Member, rating: int, duration: int = 30):
        if member.id == interaction.user.id:
            return await interaction.response.send_message("You cannot challenge yourself!!", ephemeral=True)
        
        if not (LOWER_RATING <= rating <= UPPER_RATING - 400):
            return await interaction.response.send_message(f"Invalid Rating. Use {LOWER_RATING}-{UPPER_RATING-400}", ephemeral=True)

        if not (MATCH_DURATION[0] <= duration <= MATCH_DURATION[1]):
            return await interaction.response.send_message(f"Duration must be {MATCH_DURATION[0]}-{MATCH_DURATION[1]}", ephemeral=True)

        for u in [interaction.user, member]:
            if not self.db.get_handle(interaction.guild.id, u.id):
                return await interaction.response.send_message(f"Handle for {u.display_name} is not set.", ephemeral=True)
            if self.db.is_challenging(interaction.guild.id, u.id) or self.db.is_challenged(interaction.guild.id, u.id) or self.db.in_a_match(interaction.guild.id, u.id):
                return await interaction.response.send_message(f"{u.display_name} is currently busy.", ephemeral=True)

        rating = rating - rating % 100
        await interaction.response.send_message(f"{interaction.user.mention} has challenged {member.mention} to a match (Rating: {rating}-{rating+400}, Duration: {duration}m). Type `/match accept` within 60s to start.")
        
        tme = int(time.time())
        self.db.add_to_challenge(interaction.guild.id, interaction.user.id, member.id, rating, tme, interaction.channel.id, duration)
        
        await asyncio.sleep(60)
        if self.db.is_challenging(interaction.guild.id, interaction.user.id, tme):
            await interaction.channel.send(f"Challenge from {interaction.user.mention} to {member.mention} has expired.")
            self.db.remove_challenge(interaction.guild.id, interaction.user.id)

    @app_commands.command(name="admin_start", description="Force start a match between two users (Admin only)")
    @app_commands.describe(player1="First participant", player2="Second participant", rating="Base rating", duration="Minutes")
    async def admin_start(self, interaction: discord.Interaction, player1: discord.Member, player2: discord.Member, rating: int, duration: int = 30):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("You don't have permission to use this command.", ephemeral=True)

        if player1.id == player2.id:
            return await interaction.response.send_message("Players must be different.", ephemeral=True)

        if not (LOWER_RATING <= rating <= UPPER_RATING - 400):
            return await interaction.response.send_message(f"Invalid Rating. Use {LOWER_RATING}-{UPPER_RATING-400}", ephemeral=True)

        for u in [player1, player2]:
            if not self.db.get_handle(interaction.guild.id, u.id):
                return await interaction.response.send_message(f"Handle for {u.display_name} is not set.", ephemeral=True)
            if self.db.in_a_match(interaction.guild.id, u.id):
                return await interaction.response.send_message(f"{u.display_name} is already in a match.", ephemeral=True)

        await interaction.response.defer()
        
        h1 = self.db.get_handle(interaction.guild.id, player1.id)
        h2 = self.db.get_handle(interaction.guild.id, player2.id)
        rating = rating - rating % 100
        ratings_list = [rating + i*100 for i in range(0, 5)]
        
        problems = await codeforces.find_problems([h1, h2], ratings_list)
        if not problems[0]:
            return await interaction.followup.send(f"Error fetching problems: {problems[1]}")

        class AdminChallengeData:
            def __init__(self, p1, p2, r, g, c, d):
                self.p1_id = p1
                self.p2_id = p2
                self.rating = r
                self.guild = g
                self.channel = c
                self.duration = d

        data = AdminChallengeData(player1.id, player2.id, rating, interaction.guild.id, interaction.channel.id, duration)
        self.db.add_to_ongoing(data, int(time.time()), problems[1])
        
        match_info = self.db.get_match_info(interaction.guild.id, player1.id)
        await interaction.followup.send(
            content=f"Admin {interaction.user.mention} force-started a match between {player1.mention} and {player2.mention}!",
            embed=discord_.match_problems_embed(match_info)
        )

    @app_commands.command(name="withdraw", description="Withdraw your pending challenge")
    async def withdraw(self, interaction: discord.Interaction):
        if not self.db.is_challenging(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message("You do not have an active challenge.", ephemeral=True)
        self.db.remove_challenge(interaction.guild.id, interaction.user.id)
        await interaction.response.send_message("Challenge withdrawn successfully.")

    @app_commands.command(name="decline", description="Decline a challenge sent to you")
    async def decline(self, interaction: discord.Interaction):
        if not self.db.is_challenged(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message("No-one is challenging you.", ephemeral=True)
        self.db.remove_challenge(interaction.guild.id, interaction.user.id)
        await interaction.response.send_message("Challenge declined.")

    @app_commands.command(name="accept", description="Accept a challenge sent to you")
    async def accept(self, interaction: discord.Interaction):
        if not self.db.is_challenged(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message("No-one is challenging you.", ephemeral=True)
        
        await interaction.response.defer()
        data = self.db.get_challenge_info(interaction.guild.id, interaction.user.id)
        self.db.remove_challenge(interaction.guild.id, interaction.user.id)

        h1, h2 = self.db.get_handle(interaction.guild.id, data.p1_id), self.db.get_handle(interaction.guild.id, data.p2_id)
        problems = await codeforces.find_problems([h1, h2], [data.rating + i*100 for i in range(0, 5)])

        if not problems[0]:
            return await interaction.followup.send(problems[1])

        self.db.add_to_ongoing(data, int(time.time()), problems[1])
        match_info = self.db.get_match_info(interaction.guild.id, interaction.user.id)
        await interaction.followup.send(content="Match Starting!", embed=discord_.match_problems_embed(match_info))

    # --- Match Control Commands ---
    @app_commands.command(name="invalidate", description="Force invalidate a match (Admin) or forfeit your own")
    @app_commands.describe(member="User whose match to invalidate (Admin only)")
    async def invalidate(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        
        # Admin Override Path
        if member and discord_.has_admin_privilege(interaction):
            if not self.db.in_a_match(interaction.guild.id, target.id):
                return await interaction.response.send_message("Target user is not in a match.", ephemeral=True)
            self.db.delete_match(interaction.guild.id, target.id)
            return await interaction.response.send_message("Match successfully invalidated by Admin.")

        # Self-Forfeit Path
        if not self.db.in_a_match(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message("You aren't currently in a match.", ephemeral=True)
        
        match_info = self.db.get_match_info(interaction.guild.id, interaction.user.id)
        opp_id = match_info.p1_id if match_info.p1_id != interaction.user.id else match_info.p2_id
        try:
            opponent = await interaction.guild.fetch_member(opp_id)
        except discord.NotFound:
            # If opponent left the server
            self.db.delete_match(interaction.guild.id, interaction.user.id)
            return await interaction.response.send_message("Opponent left the server. Match invalidated.")
        
        await interaction.response.send_message(f"{opponent.mention}, your opponent {interaction.user.mention} wants to forfeit the match. Type `yes` within 30s to confirm.")
        
        try:
            def check(m): return m.author == opponent and m.content.lower() == 'yes' and m.channel.id == interaction.channel.id
            await self.client.wait_for('message', timeout=30, check=check)
            self.db.delete_match(interaction.guild.id, interaction.user.id)
            await interaction.channel.send(embed=discord.Embed(description="Match has been successfully invalidated.", color=Color.green()))
        except asyncio.TimeoutError:
            await interaction.channel.send("Forfeit request timed out.")

    @app_commands.command(name="draw", description="Propose a draw for your current match")
    async def draw(self, interaction: discord.Interaction):
        if not self.db.in_a_match(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message("You aren't currently in a match.", ephemeral=True)
        
        match = self.db.get_match_info(interaction.guild.id, interaction.user.id)
        opp_id = match.p1_id if match.p1_id != interaction.user.id else match.p2_id
        try:
            opponent = await interaction.guild.fetch_member(opp_id)
        except discord.NotFound:
            return await interaction.response.send_message("Opponent could not be found in the server.", ephemeral=True)
        
        await interaction.response.send_message(f"{opponent.mention}, your opponent {interaction.user.mention} proposes a draw. Type `yes` within 30s to accept.")

        try:
            def check(m): return m.author == opponent and m.content.lower() == 'yes' and m.channel.id == interaction.channel.id
            await self.client.wait_for('message', timeout=30, check=check)
            
            # Draw Elo Calculation Logic
            a, b = updation.match_score("00000")
            ranklist = [
                [await interaction.guild.fetch_member(match.p1_id), 1 if a>=b else 2, self.db.get_match_rating(match.guild, match.p1_id)[-1]],
                [await interaction.guild.fetch_member(match.p2_id), 1 if b>=a else 2, self.db.get_match_rating(match.guild, match.p2_id)[-1]]
            ]
            res = elo.calculateChanges(sorted(ranklist, key=itemgetter(1)))
            
            for pid in [match.p1_id, match.p2_id]:
                self.db.add_rating_update(match.guild, pid, res[pid][0])
            
            self.db.delete_match(match.guild, match.p1_id)
            self.db.add_to_finished(match, "00000")
            
            embed = discord.Embed(color=Color.dark_magenta())
            pos, name, ratingChange = '', '', ''
            for user in ranklist:
                pos += f"{':first_place:' if user[1] == 1 else ':second_place:'}\n"
                name += f"{user[0].mention}\n"
                ratingChange += f"{res[user[0].id][0]} (**{'+' if res[user[0].id][1] >= 0 else ''}{res[user[0].id][1]}**)\n"
            
            embed.add_field(name="Position", value=pos)
            embed.add_field(name="User", value=name)
            embed.add_field(name="Rating changes", value=ratingChange)
            embed.set_author(name=f"Match over! Final standings\nScore: {a}-{b}")
            await interaction.channel.send(embed=embed)

        except asyncio.TimeoutError:
            await interaction.channel.send("Draw request timed out.")

    # --- Match Information Commands ---
    @app_commands.command(name="ongoing", description="Display all ongoing matches in the server")
    async def ongoing(self, interaction: discord.Interaction):
        data = self.db.get_all_matches(interaction.guild.id)
        if not data: 
            return await interaction.response.send_message("No ongoing matches.", ephemeral=True)
        
        content = discord_.ongoing_matches_embed(data)
        await paginator.Paginator(content, ["Ongoing Matches"], "Matches", ONGOING_PER_PAGE).paginate(interaction, self.client)

    @app_commands.command(name="recent", description="Show recent finished matches")
    @app_commands.describe(member="Filter matches by a specific user")
    async def recent(self, interaction: discord.Interaction, member: discord.Member = None):
        data = self.db.get_recent_matches(interaction.guild.id, member.id if member else None)
        if not data: 
            return await interaction.response.send_message("No recent matches found.", ephemeral=True)
        
        content = discord_.recent_matches_embed(data)
        await paginator.Paginator(content, ["Recent Matches"], "Finished Matches", RECENT_PER_PAGE).paginate(interaction, self.client)

    @app_commands.command(name="problems", description="Show unsolved problems for an active match")
    @app_commands.describe(member="The user whose match problems you want to view")
    async def problems(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        if not self.db.in_a_match(interaction.guild.id, target.id):
            return await interaction.response.send_message(f"{target.display_name} is not in a match.", ephemeral=True)
        
        match_info = self.db.get_match_info(interaction.guild.id, target.id)
        await interaction.response.send_message(embed=discord_.match_problems_embed(match_info))

    @app_commands.command(name="rating", description="Plot a user's match rating graph")
    @app_commands.describe(member="The user to graph")
    async def rating(self, interaction: discord.Interaction, member: discord.Member = None):
        user = member or interaction.user
        await interaction.response.defer()
        
        handle = self.db.get_handle(interaction.guild.id, user.id)
        if not handle: 
            return await interaction.followup.send(f"Handle for {user.display_name} not set.")
            
        data = self.db.get_match_rating(interaction.guild.id, user.id)
        if len(data) <= 1: 
            return await interaction.followup.send(f"User {user.display_name} is unrated! Compete in matches first.")
            
        await plot_graph(interaction, data[1:], handle)

    @app_commands.command(name="ranklist", description="Show the Elo rating leaderboard for matches")
    async def ranklist(self, interaction: discord.Interaction):
        res = self.db.get_ranklist(interaction.guild.id)
        if not res: 
            return await interaction.response.send_message("No users have played a match yet.", ephemeral=True)
        
        await interaction.response.defer()
        data = []
        for x in sorted(res, key=itemgetter(1), reverse=True):
            try:
                m = await interaction.guild.fetch_member(x[0])
                data.append([m.name, str(x[1])])
            except: 
                pass
                
        await paginator.Paginator(data, ["User", "Rating"], "Match Ratings Leaderboard", 10).paginate(interaction, self.client)

    @app_commands.command(name="update", description="Manually force a match status update for the server")
    async def update_cmd(self, interaction: discord.Interaction):
        await interaction.response.send_message("Manually triggering a match update check...")
        
        # Trigger the same update logic that the background task uses
        await updation.update_matches(self.client)
        
        # The updation script handles sending the success/standings messages to the respective channels
        await interaction.followup.send("Update check complete.", ephemeral=True)


async def setup(client):
    await client.add_cog(Matches(client))