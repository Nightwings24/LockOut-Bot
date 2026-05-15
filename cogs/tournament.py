import discord
import asyncio
import os
import time

from discord import app_commands
from discord.ext import commands
from humanfriendly import format_timespan as timeez

from data import dbconn
from utils import challonge_api, paginator, discord_, tournament_helper
from constants import BOT_INVITE, GITHUB_LINK, SERVER_INVITE, ADMIN_PRIVILEGE_ROLES

MAX_REGISTRANTS = 256

class Tournament(commands.GroupCog, name="tournament"):
    def __init__(self, client):
        self.client = client
        self.db = dbconn.DbConn()
        self.api = challonge_api.ChallongeAPI(self.client)
        super().__init__()

    # --- Help Menu ---
    def make_tournament_embed(self, interaction: discord.Interaction):
        desc = "Information about Tournament commands! **[use /tournament <command>]**\n\n"
        group = self.client.tree.get_command('tournament')
        if group:
            for cmd in group.commands:
                desc += f"`/{group.name} {cmd.name}`: **{cmd.description}**\n"
        embed = discord.Embed(description=desc, color=discord.Color.dark_magenta())
        embed.set_author(name="Lockout Tournament Help", icon_url=self.client.user.display_avatar.url)
        embed.add_field(name="Resources", value=f"[GitHub]({GITHUB_LINK}) | [Invite]({BOT_INVITE}) | [Server]({SERVER_INVITE})")
        return embed

    @app_commands.command(name="help", description="Show help for tournament commands")
    async def tourney_help(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=self.make_tournament_embed(interaction))

    @app_commands.command(name="faq", description="Frequently Asked Questions about tournaments")
    async def faq(self, interaction: discord.Interaction):
        data = [
            ["What formats are supported?", "Single Elimination, Double Elimination and Swiss"],
            ["Where will the tournament be held?", "On [Challonge](https://challonge.com). The bot will automatically setup and update brackets."],
            ["How to setup a tournament?", "Use `/tournament setup` and fill in the type and name parameters."],
            ["How to register/unregister?", "Use `/tournament register` and `/tournament unregister`. Admins can use `/tournament force_unregister`."],
            ["How to start the tournament?", "Use `/tournament begin`"],
            ["How to compete once started?", "Use `/round challenge`. The bot will ask if you want it counted in the tournament."],
            ["What if an opponent doesn't show up?", "Admins can use `/tournament forcewin <handle> <scores>`."],
            ["What if the bot gives victory to the wrong user?", "Admins can use `/tournament match_invalidate <match_number>`."]
        ]
        embed = discord.Embed(description='\n\n'.join([f':small_red_triangle_down: **{x[0]}**\n:white_small_square: {x[1]}' for x in data]), color=discord.Color.dark_green())
        embed.set_author(name="Tournament FAQ")
        await interaction.response.send_message(embed=embed)

    # --- Setup & Registration ---
    @app_commands.command(name="setup", description="Setup a new tournament")
    @app_commands.describe(tournament_type="Format of the tournament", tournament_name="Alpha-numeric string (Max 50 chars)")
    @app_commands.choices(tournament_type=[
        app_commands.Choice(name="Single Elimination", value=0),
        app_commands.Choice(name="Double Elimination", value=1),
        app_commands.Choice(name="Swiss", value=2)
    ])
    async def setup(self, interaction: discord.Interaction, tournament_type: int, tournament_name: str):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("You require 'manage server' permission to use this.", ephemeral=True)
        
        if len(tournament_name) not in range(1, 51):
            return await interaction.response.send_message("Name must be 1-50 characters max.", ephemeral=True)
        
        if any(not ch.isalnum() and ch != ' ' for ch in tournament_name):
            return await interaction.response.send_message("Name should contain only alpha-numeric characters.", ephemeral=True)
            
        if self.db.get_tournament_info(interaction.guild.id):
            return await interaction.response.send_message("A tournament is already in progress here!", ephemeral=True)

        self.db.add_tournament(interaction.guild.id, tournament_name, tournament_type, 0, "-", 0)
        types = ["Single Elimination", "Double Elimination", "Swiss"]

        desc = f"""
               Initialised a **{types[tournament_type]}** tournament. 
               To register, type `/tournament register` (Max registrations: **{MAX_REGISTRANTS}**)
               To start the tournament, type `/tournament begin` 
               """
        embed = discord.Embed(description=desc, color=discord.Color.green())
        embed.set_author(name=tournament_name)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="register", description="Register for the tournament")
    async def register(self, interaction: discord.Interaction):
        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info:
            return await interaction.response.send_message("There is no ongoing tournament.", ephemeral=True)
        if tournament_info.status != 0:
            return await interaction.response.send_message("The tournament has already begun.", ephemeral=True)
            
        handle_info = self.db.get_handle_info(interaction.guild.id, interaction.user.id)
        if not handle_info:
            return await interaction.response.send_message("Your handle is not set. Use `/handle identify` first.", ephemeral=True)
            
        registrants = self.db.get_registrants(interaction.guild.id)
        if interaction.user.id in [x.discord_id for x in registrants]:
            return await interaction.response.send_message("You have already registered.", ephemeral=True)
        if handle_info[2] in [x.handle for x in registrants]:
            return await interaction.response.send_message(f"Someone already registered with handle `{handle_info[2]}`.", ephemeral=True)
        if len(registrants) >= MAX_REGISTRANTS:
            return await interaction.response.send_message("Tournament is full!", ephemeral=True)

        self.db.add_registrant(interaction.guild.id, interaction.user.id, handle_info[2], handle_info[3], 0)
        await interaction.response.send_message(embed=discord.Embed(description=f"Successfully registered. `{MAX_REGISTRANTS-len(registrants)-1}` slots left.", color=discord.Color.green()))

    @app_commands.command(name="unregister", description="Unregister from the tournament")
    async def unregister(self, interaction: discord.Interaction):
        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info or tournament_info.status != 0:
            return await interaction.response.send_message("Cannot unregister: No pending tournament found.", ephemeral=True)
            
        registrants = self.db.get_registrants(interaction.guild.id)
        if interaction.user.id not in [x.discord_id for x in registrants]:
            return await interaction.response.send_message("You are not registered.", ephemeral=True)

        self.db.remove_registrant(interaction.guild.id, interaction.user.id)
        await interaction.response.send_message(embed=discord.Embed(description=f"Successfully unregistered. `{MAX_REGISTRANTS - len(registrants) + 1}` slots left.", color=discord.Color.green()))

    @app_commands.command(name="force_unregister", description="Forcefully unregister someone (Admin)")
    async def force_unregister(self, interaction: discord.Interaction, handle: str):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)
            
        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info or tournament_info.status != 0:
            return await interaction.response.send_message("Cannot unregister: No pending tournament found.", ephemeral=True)

        res = self.db.remove_registrant_by_handle(interaction.guild.id, handle)
        if not res:
            return await interaction.response.send_message(f"User with handle `{handle}` is not registered.", ephemeral=True)
            
        registrants = self.db.get_registrants(interaction.guild.id)
        await interaction.response.send_message(embed=discord.Embed(description=f"Unregistered `{handle}`. `{MAX_REGISTRANTS - len(registrants)}` slots left.", color=discord.Color.green()))

    # --- Info & Start Commands ---
    @app_commands.command(name="registrants", description="View users registered for the tournament")
    async def registrants(self, interaction: discord.Interaction):
        registrants = self.db.get_registrants(interaction.guild.id)
        if not registrants:
            return await interaction.response.send_message("No registrations yet.", ephemeral=True)

        data = [[str(i+1), registrants[i].handle, str(registrants[i].rating)] for i in range(len(registrants))]
        await paginator.Paginator(data, ["S No.", "Handle", "Rating"], "Tournament Registrants", 15).paginate(interaction, self.client)

    @app_commands.command(name="info", description="Get basic information about the tournament")
    async def info(self, interaction: discord.Interaction):
        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info:
            return await interaction.response.send_message("There is no ongoing tournament.", ephemeral=True)

        desc = f"**Name**: {tournament_info.name}\n"
        desc += f"**Type**: {['Single Elimination', 'Double Elimination', 'Swiss'][tournament_info.type]}\n"
        desc += f"**Registrations**: {len(self.db.get_registrants(interaction.guild.id))}\n"
        
        # This is the line that was fixed! Single quotes around the f-string inside the ternary operator.
        desc += f"**Challonge**: {'Not started yet' if tournament_info.status == 0 else f'[Link](https://challonge.com/{tournament_info.url})'}"

        embed = discord.Embed(description=desc, color=discord.Color.dark_orange())
        embed.set_author(name="Tournament Details")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="begin", description="Begin the tournament and generate brackets")
    @app_commands.describe(confirm="Select True to confirm starting (No new registrations allowed after)")
    async def begin(self, interaction: discord.Interaction, confirm: bool):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)
            
        if not confirm:
            return await interaction.response.send_message("Tournament start aborted.", ephemeral=True)

        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info:
            return await interaction.response.send_message("No ongoing tournament.", ephemeral=True)

        if tournament_info.status == 2:
            return await interaction.response.send_message("Tournament has already begun! Use `/tournament matches`.", ephemeral=True)

        registrants = self.db.get_registrants(interaction.guild.id)
        if not registrants or len(registrants) < 2:
            return await interaction.response.send_message("Not enough registrants (need at least 2).", ephemeral=True)

        logging_channel = await self.client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
        await interaction.response.defer()

        if tournament_info.status == 0:
            msg = await interaction.followup.send("Setting up tournament on Challonge...")
            tournament_resp = await self.api.add_tournament(tournament_info)
            
            if not tournament_resp or 'errors' in tournament_resp:
                if tournament_resp and 'errors' in tournament_resp:
                    await logging_channel.send(f"Error in tournament setup: {interaction.guild.id} {tournament_resp['errors']}")
                return await msg.edit(content="API Error occurred during setup. Try again later.")

            await asyncio.sleep(5)
            await msg.edit(content="Bulk adding participants to bracket...")
            participants_resp = await self.api.bulk_add_participants(tournament_resp['tournament']['id'], [{"name": f"{registrants[i].handle} ({registrants[i].rating})", "seed": i+1} for i in range(len(registrants))])

            if not participants_resp or 'errors' in participants_resp:
                await self.api.delete_tournament(tournament_resp['tournament']['id'])
                return await msg.edit(content="Error adding participants. Tournament deleted safely.")

            await asyncio.sleep(5)
            await msg.edit(content="Enabling bracket predictions...")
            predictions_resp = await self.api.open_for_predictions(tournament_resp['tournament']['id'])

            self.db.update_tournament_params(tournament_resp['tournament']['id'], tournament_resp['tournament']['url'], 1, interaction.guild.id)
            for data in participants_resp:
                self.db.map_user_to_challongeid(interaction.guild.id, registrants[data['participant']['seed']-1].discord_id, data['participant']['id'])

            desc = f"Tournament setup complete. Brackets: [Link](https://challonge.com/{tournament_resp['tournament']['url']})\n"
            desc += f"Users can make predictions [here](https://challonge.com/tournaments/{tournament_resp['tournament']['id']}/predictions/new)\n\n"
            desc += f"**Status:** Predictions Open. To officially start matches, run `/tournament begin` again.\n"
            
            embed = discord.Embed(description=desc, color=discord.Color.green())
            embed.set_author(name=tournament_info.name)
            await msg.edit(content=None, embed=embed)
            
        else:
            msg = await interaction.followup.send("Starting the tournament matches...")
            tournament_resp = await self.api.start_tournament(tournament_info.id)
            
            if not tournament_resp or 'errors' in tournament_resp:
                return await msg.edit(content="Error starting tournament on Challonge.")

            self.db.update_tournament_params(tournament_info.id, tournament_info.url, 2, interaction.guild.id)

            desc = f"The tournament has officially begun! View brackets [here](https://challonge.com/{tournament_info.url})\n\n"
            desc += "To play matches, use the `/round challenge` command. The bot will automatically link it to the tournament.\n\n"
            desc += "**Useful Commands**:\n"
            desc += "`/tournament matches`: View upcoming brackets\n"
            desc += "`/tournament forcewin`: Manually push a user through bracket\n"

            embed = discord.Embed(description=desc, color=discord.Color.green())
            embed.set_author(name=tournament_info.name)
            await msg.edit(content=None, embed=embed)

    @app_commands.command(name="delete", description="Delete the current tournament")
    @app_commands.describe(confirm="Select True to confirm deletion (Irreversible)")
    async def delete_tourney(self, interaction: discord.Interaction, confirm: bool):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)
            
        if not confirm:
            return await interaction.response.send_message("Deletion aborted.", ephemeral=True)

        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info:
            return await interaction.response.send_message("No ongoing tournament.", ephemeral=True)

        await interaction.response.defer()
        if tournament_info.status != 0:
            await self.api.delete_tournament(tournament_info.id)
        self.db.delete_tournament(interaction.guild.id)
        await interaction.followup.send("Tournament has been successfully deleted.")

    # --- Match Management ---
    @app_commands.command(name="matches", description="View upcoming tournament matches")
    async def matches(self, interaction: discord.Interaction):
        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info or tournament_info.status != 2:
            return await interaction.response.send_message("Tournament has not officially started yet.", ephemeral=True)

        await interaction.response.defer()
        matches_resp = await self.api.get_tournament_matches(tournament_info.id)

        if not matches_resp or 'errors' in matches_resp:
            return await interaction.followup.send("Error fetching matches from Challonge.")

        content = []
        for match in matches_resp:
            data = match['match']
            if data['state'] == 'open':
                desc = f"**Round {abs(data['round'])}** {'(Losers bracket)' if data['round'] < 0 else ''}\n"
                user1 = self.db.get_registrant_info(interaction.guild.id, data['player1_id'])
                user2 = self.db.get_registrant_info(interaction.guild.id, data['player2_id'])
                desc += f"{user1.handle} ({user1.rating}) **vs** {user2.handle} ({user2.rating})"
                content.append([desc]) # Wrapped in list for Paginator

        if not content:
            return await interaction.followup.send("No open matches currently.")

        await paginator.Paginator(content, ["Upcoming Matches"], f"View all at challonge.com/{tournament_info.url}", 10).paginate(interaction, self.client)

    @app_commands.command(name="forcewin", description="Grant victory to a user manually")
    @app_commands.describe(handle="Winner's Handle", winner_score="Points scored by winner", loser_score="Points scored by loser")
    async def forcewin(self, interaction: discord.Interaction, handle: str, winner_score: int, loser_score: int):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)

        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info or tournament_info.status != 2:
            return await interaction.response.send_message("Tournament is not active.", ephemeral=True)

        registrants = self.db.get_registrants(interaction.guild.id)
        challonge_id = next((u.challonge_id for u in registrants if u.handle.lower() == handle.lower()), None)

        if not challonge_id:
            return await interaction.response.send_message(f"Handle `{handle}` is not registered.", ephemeral=True)

        await interaction.response.defer()
        matches_resp = await self.api.get_tournament_matches(tournament_info.id)

        match_id, player1_id = None, None
        for match in (m['match'] for m in matches_resp if m['match']['state'] == 'open'):
            if challonge_id in (match['player1_id'], match['player2_id']):
                match_id, player1_id = match['id'], match['player1_id']
                break

        if not match_id:
            return await interaction.followup.send(f"Couldn't find an open match for `{handle}`.")

        # Format score string correctly for Challonge API (Player1-Player2)
        score_str = f"{winner_score}-{loser_score}" if challonge_id == player1_id else f"{loser_score}-{winner_score}"

        resp = await self.api.post_match_results(tournament_info.id, match_id, score_str, challonge_id)
        if not resp or 'errors' in resp:
            return await interaction.followup.send("Error reporting score to Challonge.")

        await interaction.followup.send(f"Granted victory to `{handle}`.")

        # Tournament Completion Check
        if await tournament_helper.validate_tournament_completion(tournament_info.guild, self.api, self.db):
            await self.api.finish_tournament(tournament_info.id)
            winner_handle = await tournament_helper.get_winner(tournament_info.id, self.api)
            await interaction.channel.send(embed=tournament_helper.tournament_over_embed(tournament_info.guild, winner_handle, self.db))
            self.db.delete_tournament(tournament_info.guild)
            self.db.add_to_finished_tournaments(tournament_info, winner_handle)

    @app_commands.command(name="forcedraw", description="Force draw a match (Swiss only)")
    async def forcedraw(self, interaction: discord.Interaction, handle: str, p1_score: int, p2_score: int):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)

        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info or tournament_info.status != 2 or tournament_info.type != 2:
            return await interaction.response.send_message("Swiss tournament must be active.", ephemeral=True)

        # Implementation mirrors forcewin but sends "tie" to Challonge
        registrants = self.db.get_registrants(interaction.guild.id)
        challonge_id = next((u.challonge_id for u in registrants if u.handle.lower() == handle.lower()), None)
        
        if not challonge_id:
            return await interaction.response.send_message(f"Handle `{handle}` is not registered.", ephemeral=True)

        await interaction.response.defer()
        matches_resp = await self.api.get_tournament_matches(tournament_info.id)
        
        match_id = next((m['match']['id'] for m in matches_resp if m['match']['state'] == 'open' and challonge_id in (m['match']['player1_id'], m['match']['player2_id'])), None)
        
        if not match_id:
            return await interaction.followup.send("No open match found.")

        score_str = f"{p1_score}-{p2_score}"
        resp = await self.api.post_match_results(tournament_info.id, match_id, score_str, "tie")
        if not resp or 'errors' in resp:
            return await interaction.followup.send("Error reporting tie to Challonge.")

        await interaction.followup.send(f"Match involving `{handle}` drawn.")

        if await tournament_helper.validate_tournament_completion(tournament_info.guild, self.api, self.db):
            await self.api.finish_tournament(tournament_info.id)
            winner_handle = await tournament_helper.get_winner(tournament_info.id, self.api)
            await interaction.channel.send(embed=tournament_helper.tournament_over_embed(tournament_info.guild, winner_handle, self.db))
            self.db.delete_tournament(tournament_info.guild)
            self.db.add_to_finished_tournaments(tournament_info, winner_handle)

    @app_commands.command(name="match_invalidate", description="Invalidate a reported Challonge match result")
    @app_commands.describe(match_number="Match number on the Challonge bracket")
    async def match_invalidate(self, interaction: discord.Interaction, match_number: int):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)

        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        if not tournament_info or tournament_info.status != 2:
            return await interaction.response.send_message("No active tournament.", ephemeral=True)

        await interaction.response.defer()
        matches_resp = await self.api.get_tournament_matches(tournament_info.id)
        
        match_id = next((m['match']['id'] for m in matches_resp if m['match']['state'] == 'complete' and m['match']['suggested_play_order'] == match_number), None)

        if match_id:
            await self.api.invalidate_match(tournament_info.id, match_id)
            await interaction.followup.send(f"Invalidated match #{match_number}. Dependent brackets reset.")
        else:
            await interaction.followup.send(f"Could not find a completed match #{match_number}.")

    @app_commands.command(name="recent", description="View list of recently completed tournaments")
    async def recent(self, interaction: discord.Interaction):
        data = self.db.get_recent_tournaments(interaction.guild.id)
        if not data:
            return await interaction.response.send_message("No tournaments have been played yet.", ephemeral=True)

        content = []
        for i, t in enumerate(data):
            t_type = ['Single Elimination', 'Double Elimination', 'Swiss'][t.type]
            desc = f"`{len(data)-i}.` [{t.name}](https://challonge.com/{t.url}) won by [{t.winner}](https://codeforces.com/profile/{t.winner}) | {t_type} | {timeez(int(time.time()) - t.time)}"
            content.append([desc])

        await paginator.Paginator(content, ["Recent Tournaments"], "Tournaments", 10).paginate(interaction, self.client)

async def setup(client):
    await client.add_cog(Tournament(client))