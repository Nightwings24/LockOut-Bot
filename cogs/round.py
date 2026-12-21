import discord
import asyncio
import os
import math
import traceback
import time

from discord import app_commands, Embed, Color
from discord.ext import commands
from discord.ext.commands import BucketType

from data import dbconn
from utils import cf_api, discord_, codeforces, updation, elo, tournament_helper, challonge_api, paginator, tasks
from constants import AUTO_UPDATE_TIME, ADMIN_PRIVILEGE_ROLES

MAX_ROUND_USERS = 5
LOWER_RATING = 800
UPPER_RATING = 3600
MATCH_DURATION = [5, 180]
MAX_PROBLEMS = 6
MAX_ALTS = 5
ROUNDS_PER_PAGE = 5

class RoundConfigModal(discord.ui.Modal):
    def __init__(self, title, problem_cnt):
        super().__init__(title=title)
        self.problem_cnt = problem_cnt
        self.ratings = discord.ui.TextInput(label="Problem Ratings", placeholder=f"Enter {problem_cnt} space-separated ratings (e.g. 800 1200...)", required=True)
        self.points = discord.ui.TextInput(label="Problem Points", placeholder=f"Enter {problem_cnt} space-separated points (e.g. 100 300...)", required=True)
        self.add_item(self.ratings)
        self.add_item(self.points)

class Round(commands.GroupCog, name="round"):
    def __init__(self, client):
        self.client = client
        self.db = dbconn.DbConn()
        self.cf = cf_api.CodeforcesAPI()
        self.api = challonge_api.ChallongeAPI(self.client)
        super().__init__()

    # --- Utility Methods ---
    def make_round_embed(self, interaction: discord.Interaction):
        desc = "Information about Round related commands! **[use /round <command>]**\n\n"
        group = self.client.tree.get_command('round')
        for cmd in group.commands:
            desc += f"`/{group.name} {cmd.name}`: **{cmd.description}**\n"
        embed = discord.Embed(description=desc, color=discord.Color.dark_magenta())
        embed.set_author(name="Lockout Help", icon_url=self.client.user.display_avatar.url)
        return embed

    @app_commands.command(name="help", description="Show help for round commands")
    async def round_help(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=self.make_round_embed(interaction))

    # --- Main Round Logic ---
    @app_commands.command(name="challenge", description="Challenge multiple users to a round")
    @app_commands.describe(user2="Opponent 2", user3="Opponent 3", user4="Opponent 4", user5="Opponent 5")
    async def challenge(self, interaction: discord.Interaction, user2: discord.Member, user3: discord.Member = None, user4: discord.Member = None, user5: discord.Member = None):
        users = [interaction.user, user2]
        for u in [user3, user4, user5]:
            if u: users.append(u)
        
        users = list(set(users)) # Unique users
        if len(users) > MAX_ROUND_USERS:
            return await interaction.response.send_message(f"Atmost {MAX_ROUND_USERS} users allowed.", ephemeral=True)

        for u in users:
            if not self.db.get_handle(interaction.guild.id, u.id):
                return await interaction.response.send_message(f"Handle for {u.display_name} not set.", ephemeral=True)
            if self.db.in_a_round(interaction.guild.id, u.id):
                return await interaction.response.send_message(f"{u.display_name} is already in a round.", ephemeral=True)

        # Joining Phase with Buttons
        view = discord.ui.View(timeout=30)
        button = discord.ui.Button(label="Join Round", style=discord.ButtonStyle.green, emoji="✅")
        view.add_item(button)
        
        joined = {interaction.user.id}
        embed = discord.Embed(description=f"{' '.join(u.mention for u in users)} Click below to join. Needs all participants.", color=Color.purple())
        await interaction.response.send_message(embed=embed, view=view)
        msg = await interaction.original_response()

        async def button_callback(inter):
            if inter.user.id not in [u.id for u in users]:
                return await inter.response.send_message("You aren't invited!", ephemeral=True)
            joined.add(inter.user.id)
            if len(joined) == len(users):
                view.stop()
                await inter.response.send_message("All joined! Check your DMs/Chat for setup.", ephemeral=True)
            else:
                await inter.response.send_message(f"Joined! ({len(joined)}/{len(users)})", ephemeral=True)

        button.callback = button_callback
        if not await view.wait(): # If wait() returns False, it finished. True means timeout.
            # Setup inputs (Using simple chat follow-ups for stability in multi-step setup)
            # 1. Problem count
            p_cnt_resp = await discord_.get_time_response(self.client, interaction, f"{interaction.user.mention} Number of problems [1-{MAX_PROBLEMS}]:", 30, interaction.user, [1, MAX_PROBLEMS])
            if not p_cnt_resp[0]: return
            p_cnt = p_cnt_resp[1]

            # 2. Duration
            dur_resp = await discord_.get_time_response(self.client, interaction, f"Duration in minutes {MATCH_DURATION}:", 30, interaction.user, MATCH_DURATION)
            if not dur_resp[0]: return
            duration = dur_resp[1]

            # 3. Ratings
            rat_resp = await discord_.get_seq_response(self.client, interaction, f"Enter {p_cnt} ratings ({LOWER_RATING}-{UPPER_RATING}):", 60, p_cnt, interaction.user, [LOWER_RATING, UPPER_RATING])
            if not rat_resp[0]: return
            ratings = rat_resp[1]

            # 4. Points
            pts_resp = await discord_.get_seq_response(self.client, interaction, f"Enter {p_cnt} points (100-10000):", 60, p_cnt, interaction.user, [100, 10000])
            if not pts_resp[0]: return
            points = pts_resp[1]

            # 5. Repeat
            rep_resp = await discord_.get_time_response(self.client, interaction, "New problem on solve? (1: Yes, 0: No):", 30, interaction.user, [0, 1])
            if not rep_resp[0]: return
            repeat = rep_resp[1]

            # 6. Alts
            alts_resp = await discord_.get_alt_response(self.client, interaction, "Any alts? (none or `alts: h1 h2`):", MAX_ALTS, 60, interaction.user)
            alts = alts_resp[1] if alts_resp else []

            # 7. Tournament check
            tournament = 0
            if len(users) == 2 and (await tournament_helper.is_a_match(interaction.guild.id, users[0].id, users[1].id, self.api, self.db)):
                t_resp = await discord_.get_time_response(self.client, interaction, "Count in tournament? (1: Yes, 0: No):", 30, interaction.user, [0, 1])
                tournament = t_resp[1] if t_resp[0] else 0

            # Finalize
            await interaction.channel.send("Fetching problems...")
            handles = [self.db.get_handle(interaction.guild.id, x.id) for x in users] + alts
            probs = await codeforces.find_problems(handles, ratings)
            if not probs[0]: return await interaction.channel.send(probs[1])

            self.db.add_to_ongoing_round(interaction, users, ratings, points, probs[1], duration, repeat, alts, tournament)
            round_info = self.db.get_round_info(interaction.guild.id, users[0].id)
            await interaction.channel.send(embed=discord_.round_problems_embed(round_info))
        else:
            await interaction.channel.send("Round setup timed out.")

    @app_commands.command(name="ongoing", description="View ongoing rounds")
    async def ongoing(self, interaction: discord.Interaction):
        data = self.db.get_all_rounds(interaction.guild.id)
        if not data: return await interaction.response.send_message("No ongoing rounds.", ephemeral=True)
        content = discord_.ongoing_rounds_embed(data)
        await paginator.Paginator(content, ["Ongoing Rounds"], "Rounds", ROUNDS_PER_PAGE).paginate(interaction, self.client)

    @app_commands.command(name="invalidate", description="Invalidate a round (Admin/Self)")
    async def invalidate(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        if member and not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin permissions required.", ephemeral=True)
        
        if not self.db.in_a_round(interaction.guild.id, target.id):
            return await interaction.response.send_message("User is not in a round.", ephemeral=True)
        # A player losing a match must not be able to cancel it; only solo rounds can be cancelled by the player
        round_info = self.db.get_round_info(interaction.guild.id, target.id)
        if len(round_info.users.split()) > 1 and not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Only organisers can cancel a round with other players. Ask one to use `/tournament void`.", ephemeral=True)

        self.db.delete_round(interaction.guild.id, round_info.users)
        await interaction.response.send_message("Round deleted.")

    @app_commands.command(name="recent", description="Show recent rounds")
    @app_commands.describe(user="Filter by user")
    async def recent(self, interaction: discord.Interaction, user: discord.Member = None):
        data = self.db.get_recent_rounds(interaction.guild.id, str(user.id) if user else None)
        if not data: return await interaction.response.send_message("No recent rounds.", ephemeral=True)
        content = discord_.recent_rounds_embed(data)
        await paginator.Paginator(content, ["Recent Rounds"], "Finished", ROUNDS_PER_PAGE).paginate(interaction, self.client)

    @app_commands.command(name="problems", description="View problems of your current round")
    async def problems(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        if not self.db.in_a_round(interaction.guild.id, target.id):
            return await interaction.response.send_message("User not in a round.", ephemeral=True)
        await interaction.response.send_message(embed=discord_.round_problems_embed(self.db.get_round_info(interaction.guild.id, target.id)))

    @app_commands.command(name="update", description="Manually update round standings")
    async def update_cmd(self, interaction: discord.Interaction):
        await interaction.response.send_message("Updating server rounds...")
        await tasks.update_rounds(self.client)
        await interaction.followup.send("Update check complete.", ephemeral=True)

async def setup(client):
    await client.add_cog(Round(client))