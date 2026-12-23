import discord
import asyncio
import os
import time
import types

from discord import app_commands
from discord.ext import commands
from humanfriendly import format_timespan as timeez

from data import dbconn
from utils import challonge_api, paginator, discord_, tournament_helper, codeforces, updation, challonge_link
from constants import BOT_INVITE, GITHUB_LINK, SERVER_INVITE, ADMIN_PRIVILEGE_ROLES
from constants import DUEL_PROBLEM_COUNT, DUEL_POINTS, DUEL_RATING_STEP, DUEL_DURATION, DUEL_ACCEPT_TIMEOUT

DUEL_LOWER_RATING = 800
DUEL_UPPER_RATING = 3500 - DUEL_RATING_STEP * (DUEL_PROBLEM_COUNT - 1)


class DuelAcceptView(discord.ui.View):
    """Accept/Decline buttons that only the challenged player can use."""

    def __init__(self, opponent: discord.Member):
        super().__init__(timeout=DUEL_ACCEPT_TIMEOUT)
        self.opponent = opponent
        self.accepted = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message("Only the challenged player can answer this.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.green)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = True
        await interaction.response.edit_message(view=None)
        self.stop()

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.red)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = False
        await interaction.response.edit_message(view=None)
        self.stop()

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
        embed.add_field(name="Resources", value=f"[GitHub]({GITHUB_LINK}) | [Invite]({BOT_INVITE}) ")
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
            ["How to compete once started?", "Use `/tournament duel @opponent <rating>`. Your opponent accepts to agree on the difficulty; if you can't agree, an organiser starts it with `/tournament admin_duel`."],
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
            desc += "To play your bracket match, use `/tournament duel @opponent <rating>`. The result is reported to the bracket automatically.\n\n"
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

    # --- Official tournament match (rulebook format) ---
    async def _duel_problems(self, interaction, player1, player2, rating):
        """Validate a duel. Returns (ratings, linked, None) or (None, None, error message).

        linked is True when the bot runs the tournament on Challonge: the pair must have an open
        bracket match and the result is reported automatically. With no tournament set up in the
        bot, the duel is standalone and organisers record the result on Challonge themselves.
        """
        if player1.id == player2.id:
            return None, None, "Players must be different."
        if not (DUEL_LOWER_RATING <= rating <= DUEL_UPPER_RATING):
            return None, None, f"Base rating must be between {DUEL_LOWER_RATING} and {DUEL_UPPER_RATING}."
        for u in (player1, player2):
            if not self.db.get_handle(interaction.guild.id, u.id):
                return None, None, f"Handle for {u.display_name} is not set."
            if self.db.in_a_round(interaction.guild.id, u.id) or self.db.in_a_match(interaction.guild.id, u.id):
                return None, None, f"{u.display_name} is already in a match or round."
        tournament_info = self.db.get_tournament_info(interaction.guild.id)
        linked = tournament_info is not None
        if linked:
            if tournament_info.status != 2:
                return None, None, "The tournament set up in the bot has not officially started."
            if not await tournament_helper.is_a_match(interaction.guild.id, player1.id, player2.id, self.api, self.db):
                return None, None, f"{player1.display_name} and {player2.display_name} do not have an open match in the bracket."
        rating -= rating % DUEL_RATING_STEP
        return [rating + i * DUEL_RATING_STEP for i in range(DUEL_PROBLEM_COUNT)], linked, None

    async def _start_duel(self, interaction, player1, player2, ratings, linked, header):
        """Pick problems and start the duel as a round. interaction must already be deferred/answered."""
        handles = [self.db.get_handle(interaction.guild.id, u.id) for u in (player1, player2)]
        probs = await codeforces.find_problems(handles, ratings)
        if not probs[0]:
            return await interaction.channel.send(f"Could not start the match: {probs[1]}")
        # Re-check: either player may have joined something while problems were being fetched
        for u in (player1, player2):
            if self.db.in_a_round(interaction.guild.id, u.id) or self.db.in_a_match(interaction.guild.id, u.id):
                return await interaction.channel.send(f"Could not start the match: {u.display_name} is already in a match or round.")
        # A round with repeat=0: the round engine ranks by points, then by time of last score.
        # tournament=1 makes it report the result to Challonge when it ends.
        self.db.add_to_ongoing_round(interaction, [player1, player2], ratings, DUEL_POINTS, probs[1],
                                     DUEL_DURATION, 0, [], 1 if linked else 0)
        round_info = self.db.get_round_info(interaction.guild.id, player1.id)
        note = "" if linked else "\nThe result will not be sent to Challonge automatically; organisers record it."
        if not linked and challonge_link.enabled(interaction.guild.id):
            mapped = set(self.db.get_challonge_players(challonge_link.tournament()).values())
            if {player1.id, player2.id} <= mapped and challonge_link.can_report():
                note = "\nThe result will be sent to Challonge when the match ends."
        await interaction.channel.send(content=f"{header}\n{player1.mention} vs {player2.mention} — "
                                               f"{DUEL_DURATION} minutes, good luck!{note}",
                                       embed=discord_.round_problems_embed(round_info))

    @app_commands.command(name="duel", description="Challenge your opponent to the official tournament match")
    @app_commands.describe(opponent="Your tournament opponent",
                           rating="Rating of the easiest problem; the 5 problems go up by 100 each")
    async def duel(self, interaction: discord.Interaction, opponent: discord.Member, rating: int):
        # The bracket check calls Challonge, which can take longer than Discord's 3-second reply window
        await interaction.response.defer()
        ratings, linked, error = await self._duel_problems(interaction, interaction.user, opponent, rating)
        if error:
            return await interaction.followup.send(error)

        view = DuelAcceptView(opponent)
        await interaction.followup.send(
            f"{opponent.mention}, {interaction.user.mention} challenges you to your tournament match.\n"
            f"Problem ratings: **{', '.join(map(str, ratings))}** | Points: **{', '.join(map(str, DUEL_POINTS))}** | "
            f"Duration: **{DUEL_DURATION} min**\n"
            f"Accept within {DUEL_ACCEPT_TIMEOUT} seconds if you agree on the difficulty.",
            view=view)
        await view.wait()

        if view.accepted is None:
            return await interaction.followup.send("Challenge expired. Try again, or ask an organiser to use `/tournament admin_duel`.")
        if not view.accepted:
            return await interaction.followup.send(
                f"{opponent.mention} declined. If you cannot agree on the difficulty, an organiser will pick it "
                f"based on both players' ratings with `/tournament admin_duel`.")
        await self._start_duel(interaction, interaction.user, opponent, ratings, linked, "Tournament match accepted!")

    @app_commands.command(name="admin_duel", description="Start an official tournament match with a chosen difficulty (Admin)")
    @app_commands.describe(player1="First player", player2="Second player",
                           rating="Rating of the easiest problem; the 5 problems go up by 100 each")
    async def admin_duel(self, interaction: discord.Interaction, player1: discord.Member, player2: discord.Member, rating: int):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)
        await interaction.response.defer()
        ratings, linked, error = await self._duel_problems(interaction, player1, player2, rating)
        if error:
            return await interaction.followup.send(error)
        await interaction.followup.send(f"Starting tournament match (ratings {', '.join(map(str, ratings))})...")
        await self._start_duel(interaction, player1, player2, ratings, linked,
                               f"Tournament match started by organiser {interaction.user.mention}.")

    # --- Organiser overview and match control ---
    @app_commands.command(name="live", description="Show every match running in this server")
    async def live(self, interaction: discord.Interaction):
        guild_id = interaction.guild.id
        now = int(time.time())
        lines = []
        for r in self.db.get_all_rounds(guild_id):
            users = list(map(int, r.users.split()))
            ranks = updation.round_score(users, list(map(int, r.status.split())), list(map(int, r.times.split())))
            players = " vs ".join(f"**{self.db.get_handle(guild_id, u.id)}** {u.points}" for u in ranks)
            left = r.time + 60 * r.duration - now
            remaining = sum(p != '0' for p in r.problems.split())
            kind = "Practice" if len(users) == 1 else ("Tournament" if r.tournament else "Round")
            lines.append(f"`{kind}` {players} | {remaining} problem(s) left | "
                         f"{'ends <t:%d:R>' % (r.time + 60 * r.duration) if left > 0 else 'finishing'} | <#{r.channel}>")
        for m in self.db.get_all_matches(guild_id):
            a, b = updation.match_score(m.status)
            h1, h2 = self.db.get_handle(guild_id, m.p1_id), self.db.get_handle(guild_id, m.p2_id)
            lines.append(f"`Match` **{h1}** {a} vs {b} **{h2}** | ends <t:{m.time + 60 * m.duration}:R> | <#{m.channel}>")
        if not lines:
            return await interaction.response.send_message("No matches are running right now.", ephemeral=True)

        # Several embeds if needed: one embed description holds at most 4096 characters
        embeds, chunk = [], ""
        for line in lines:
            if len(chunk) + len(line) + 1 > 4000:
                embeds.append(chunk)
                chunk = ""
            chunk += line + "\n"
        embeds.append(chunk)
        embeds = [discord.Embed(description=c, color=discord.Color.blurple()) for c in embeds[:10]]
        embeds[0].set_author(name=f"Live matches ({len(lines)})")
        await interaction.response.send_message(embeds=embeds)

    # --- Challonge bracket (made on challonge.com, read by the bot) ---
    def _bracket_name(self, guild_id, players):
        def name_of(pid, challonge_name):
            discord_id = players.get(int(pid)) if pid else None
            handle = self.db.get_handle(guild_id, discord_id) if discord_id else None
            return f"{challonge_name} ({handle})" if handle else challonge_name
        return name_of

    @app_commands.command(name="bracket", description="Show the Challonge bracket: open matches and latest results")
    @app_commands.describe(refresh="Read the bracket from Challonge now instead of the saved copy (Admin)")
    async def bracket(self, interaction: discord.Interaction, refresh: bool = False):
        if not challonge_link.enabled(interaction.guild.id):
            return await interaction.response.send_message("No Challonge bracket is linked to this server.", ephemeral=True)
        if refresh and not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Only organisers can force a refresh.", ephemeral=True)
        await interaction.response.defer()
        try:
            cache = await challonge_link.get_bracket(force=refresh)
        except (challonge_link.BudgetError, challonge_link.ChallongeError) as e:
            cache = challonge_link.cached()
            if not cache:
                return await interaction.followup.send(f"Could not read the bracket: {e}")
        players = self.db.get_challonge_players(challonge_link.tournament())
        info = challonge_link.summary(cache, self._bracket_name(interaction.guild.id, players))

        lines = [f"`{m['id']}` {m['round']}: " + " vs ".join(m["players"]) for m in info["open"]]
        desc = "\n".join(lines) if lines else "No open matches right now."
        if len(desc) > 4000:
            desc = desc[:3990].rsplit("\n", 1)[0] + "\n..."
        embed = discord.Embed(title=info["name"] or "Bracket", url=info["url"],
                              description=f"**Open matches ({len(info['open'])})**\n{desc}",
                              color=discord.Color.orange())
        recent = []
        for m in info["recent"]:
            scores = "-".join(str(x if x is not None else 0) for x in m["scores"])
            names = [f"**{p}**" if p == m["winner"] else p for p in m["players"]]
            recent.append(f"`{m['id']}` {' vs '.join(names)}: {scores}")
        while recent and len("\n".join(recent)) > 1024:
            recent.pop()
        if recent:
            embed.add_field(name=f"Latest results ({info['completed']} played, winners in bold)", value="\n".join(recent), inline=False)
        if info["waiting"]:
            text = ", ".join(f"{m['players'][0]} ({m['round']})" for m in info["waiting"])
            embed.add_field(name=f"Waiting for an opponent ({len(info['waiting'])})", value=text[:1024], inline=False)
        used, limit = challonge_link.usage()
        age = max(0, int(time.time()) - (info["fetched_at"] or 0)) // 60
        embed.set_footer(text=f"Read from Challonge {age} min ago | Challonge requests this month: {used}/{limit}")
        await interaction.followup.send(embed=embed)

    async def _participant_autocomplete(self, interaction: discord.Interaction, current: str):
        cache = challonge_link.cached() or {}
        seen, out = set(), []
        for pid, name in sorted(cache.get("participants", {}).items(), key=lambda x: x[1].lower()):
            if name in seen or current.lower() not in name.lower():
                continue
            seen.add(name)
            out.append(app_commands.Choice(name=name[:100], value=pid))
        return out[:25]

    @app_commands.command(name="challonge_link", description="Link a Challonge bracket player to a Discord member (Admin)")
    @app_commands.describe(participant="Player name as it appears on Challonge", member="Their Discord account")
    @app_commands.autocomplete(participant=_participant_autocomplete)
    async def challonge_link_player(self, interaction: discord.Interaction, participant: str, member: discord.Member):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)
        if not challonge_link.enabled(interaction.guild.id):
            return await interaction.response.send_message("No Challonge bracket is linked to this server.", ephemeral=True)
        people = (challonge_link.cached() or {}).get("participants", {})
        if participant not in people:
            return await interaction.response.send_message("Pick the player from the list.", ephemeral=True)
        self.db.set_challonge_player(challonge_link.tournament(), int(participant), member.id)
        handle = self.db.get_handle(interaction.guild.id, member.id)
        await interaction.response.send_message(
            f"Challonge player **{people[participant]}** is now {member.mention}"
            + (f" (`{handle}`)." if handle else ". They have no Codeforces handle linked yet."))

    @app_commands.command(name="void", description="Cancel a running match without results or rating changes (Admin)")
    @app_commands.describe(player="Any player in the match", replay="Start it again right away with new problems",
                           reason="Shown to the players")
    async def void(self, interaction: discord.Interaction, player: discord.Member, replay: bool = False, reason: str = None):
        if not discord_.has_admin_privilege(interaction):
            return await interaction.response.send_message("Admin privileges required.", ephemeral=True)
        guild_id = interaction.guild.id
        why = f" Reason: {reason}" if reason else ""

        if self.db.in_a_match(guild_id, player.id):
            m = self.db.get_match_info(guild_id, player.id)
            self.db.delete_match(guild_id, player.id)
            msg = f"Match <@{m.p1_id}> vs <@{m.p2_id}> was voided by {interaction.user.mention}.{why}"
            if replay:
                msg += "\nReplay is only available for tournament matches and rounds; start a new one with `/match admin_start`."
            return await interaction.response.send_message(msg)

        if not self.db.in_a_round(guild_id, player.id):
            return await interaction.response.send_message(f"{player.display_name} is not in a match.", ephemeral=True)

        await interaction.response.defer()
        r = self.db.get_round_info(guild_id, player.id)
        self.db.delete_round(guild_id, r.users)
        users = list(map(int, r.users.split()))
        mentions = " ".join(f"<@{u}>" for u in users)
        channel = self.client.get_channel(r.channel) or interaction.channel
        await interaction.followup.send(f"Voided the match of {mentions}. No result or rating change was recorded.{why}")
        if channel.id != interaction.channel.id:
            await channel.send(f"{mentions} your match was voided by an organiser.{why}")
        if not replay:
            return

        # Same format and settings; problems the players have already seen are left out
        seen = [self.db.get_problems(p)[0].name for p in r.problems.split() if p != '0' and self.db.get_problems(p)]
        handles = [self.db.get_handle(guild_id, u) for u in users]
        ratings = list(map(int, r.rating.split()))
        probs = await codeforces.find_problems(handles, ratings, exclude_names=seen)
        if not probs[0]:
            return await interaction.followup.send(f"Could not start the replay: {probs[1]}")
        target = types.SimpleNamespace(guild=interaction.guild, channel=channel)
        self.db.add_to_ongoing_round(target, [types.SimpleNamespace(id=u) for u in users], ratings,
                                     list(map(int, r.points.split())), probs[1], r.duration, r.repeat, [], r.tournament)
        await channel.send(content=f"Replay started: {mentions}, {r.duration} minutes, good luck!",
                           embed=discord_.round_problems_embed(self.db.get_round_info(guild_id, users[0])))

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