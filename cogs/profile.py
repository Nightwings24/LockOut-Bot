import discord

from discord import app_commands
from discord.ext import commands

from data import dbconn
from utils import discord_, codeforces, updation
from constants import DUEL_POINTS, DUEL_RATING_STEP, DUEL_PROBLEM_COUNT, DUEL_DURATION

PRACTICE_DURATION = [10, 180]
PRACTICE_LOWER_RATING = 800
PRACTICE_UPPER_RATING = 3500 - DUEL_RATING_STEP * (DUEL_PROBLEM_COUNT - 1)


def _mmss(seconds):
    return f"{int(seconds) // 60} min {int(seconds) % 60:02d} s"


class Profile(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.db = dbconn.DbConn()

    def _results(self, guild_id, user_id, opponent_id=None):
        """Win/draw/loss and points from finished rounds (duels) and /match matches."""
        res = {"win": 0, "draw": 0, "loss": 0, "points": 0, "played": 0, "practice": 0}
        for r in self.db.get_recent_rounds(guild_id):
            users = list(map(int, r.users.split()))
            if user_id not in users:
                continue
            if len(users) == 1:
                if opponent_id is None:
                    res["practice"] += 1
                continue
            if opponent_id is not None and (opponent_id not in users or len(users) != 2):
                continue
            ranks = {u.id: u for u in updation.round_score(users, list(map(int, r.status.split())), list(map(int, r.times.split())))}
            me = ranks[user_id]
            shared_first = sum(u.rank == 1 for u in ranks.values()) > 1
            res["played"] += 1
            res["points"] += me.points
            if me.rank == 1:
                res["draw" if shared_first else "win"] += 1
            else:
                res["loss"] += 1
        for m in self.db.get_recent_matches(guild_id, user_id):
            if opponent_id is not None and opponent_id not in (m.p1_id, m.p2_id):
                continue
            a, b = updation.match_score(m.status)
            mine, theirs = (a, b) if m.p1_id == user_id else (b, a)
            res["played"] += 1
            res["points"] += mine
            res["win" if mine > theirs else "loss" if mine < theirs else "draw"] += 1
        return res

    @app_commands.command(name="profile", description="Match record and solve stats for a player")
    @app_commands.describe(member="Player to look up (default: you)", opponent="Show only matches against this player")
    async def profile(self, interaction: discord.Interaction, member: discord.Member = None, opponent: discord.Member = None):
        member = member or interaction.user
        guild_id = interaction.guild.id
        info = self.db.get_handle_info(guild_id, member.id)
        if not info:
            return await interaction.response.send_message(f"{member.display_name} has not linked a Codeforces handle.", ephemeral=True)
        handle, cf_rating = info[2], info[3]

        if opponent:
            opp = self.db.get_handle(guild_id, opponent.id) or opponent.display_name
            r = self._results(guild_id, member.id, opponent.id)
            embed = discord.Embed(description=f"[{handle}](https://codeforces.com/profile/{handle}) vs **{opp}**",
                                  color=discord.Color.dark_blue())
            embed.add_field(name="Matches", value=str(r["played"]))
            embed.add_field(name="W / D / L", value=f"{r['win']} / {r['draw']} / {r['loss']}")
            embed.add_field(name="Points scored", value=str(r["points"]))
            embed.set_author(name="Head to head")
            return await interaction.response.send_message(embed=embed)

        r = self._results(guild_id, member.id)
        elo = self.db.get_match_rating(guild_id, member.id)

        # Per-solve stats from the solve log: time since the player's previous solve (or the start)
        solves = sorted(self.db.get_user_solves(guild_id, member.id), key=lambda s: (s.round_time, s.time))
        fastest, last = None, {}
        for s in solves:
            since = last.get(s.round_time, s.round_time)
            last[s.round_time] = s.time
            if fastest is None or s.time - since < fastest[0]:
                fastest = (s.time - since, s)
        hardest = max(solves, key=lambda s: s.rating, default=None)

        embed = discord.Embed(description=f"{member.mention} · [{handle}](https://codeforces.com/profile/{handle})",
                              color=discord.Color.dark_blue())
        embed.set_author(name="Profile")
        embed.add_field(name="Codeforces rating", value=str(cf_rating))
        embed.add_field(name="Lockout rating", value=str(elo[-1]) if len(elo) > 1 else "Unrated")
        embed.add_field(name="Matches", value=str(r["played"]))
        embed.add_field(name="W / D / L", value=f"{r['win']} / {r['draw']} / {r['loss']}")
        embed.add_field(name="Avg points", value=str(round(r["points"] / r["played"])) if r["played"] else "-")
        embed.add_field(name="Practice rounds", value=str(r["practice"]))
        embed.add_field(name="Problems solved", value=str(len(solves)))
        if hardest:
            embed.add_field(name="Hardest solve", value=f"{hardest.rating} ({hardest.problem})")
        if fastest:
            embed.add_field(name="Fastest solve", value=f"{_mmss(fastest[0])} ({fastest[1].rating})")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="practice", description="Solo timed practice in the tournament format, no rating change")
    @app_commands.describe(rating="Rating of the easiest problem (default: based on your Codeforces rating)",
                           duration=f"Minutes ({PRACTICE_DURATION[0]}-{PRACTICE_DURATION[1]}, default {DUEL_DURATION})")
    async def practice(self, interaction: discord.Interaction, rating: int = None, duration: int = DUEL_DURATION):
        guild_id = interaction.guild.id
        info = self.db.get_handle_info(guild_id, interaction.user.id)
        if not info:
            return await interaction.response.send_message("Link your handle first with `/handle identify`.", ephemeral=True)
        if self.db.in_a_round(guild_id, interaction.user.id) or self.db.in_a_match(guild_id, interaction.user.id):
            return await interaction.response.send_message("You are already in a match or round.", ephemeral=True)
        if not PRACTICE_DURATION[0] <= duration <= PRACTICE_DURATION[1]:
            return await interaction.response.send_message(f"Duration must be {PRACTICE_DURATION[0]}-{PRACTICE_DURATION[1]} minutes.", ephemeral=True)
        if rating is None:
            # A little below the player's Codeforces rating; 800 for unrated players
            rating = (info[3] or 1000) - 200
        rating = max(PRACTICE_LOWER_RATING, min(PRACTICE_UPPER_RATING, rating - rating % DUEL_RATING_STEP))
        ratings = [rating + i * DUEL_RATING_STEP for i in range(DUEL_PROBLEM_COUNT)]

        await interaction.response.defer()
        probs = await codeforces.find_problems([info[2]], ratings)
        if not probs[0]:
            return await interaction.followup.send(f"Could not start practice: {probs[1]}")
        if self.db.in_a_round(guild_id, interaction.user.id) or self.db.in_a_match(guild_id, interaction.user.id):
            return await interaction.followup.send("You are already in a match or round.")
        self.db.add_to_ongoing_round(interaction, [interaction.user], ratings, DUEL_POINTS, probs[1], duration, 0, [], 0)
        await interaction.followup.send(
            content=f"Practice started for {interaction.user.mention}: {duration} minutes, no rating change. "
                    f"Cancel any time with `/round invalidate`.",
            embed=discord_.round_problems_embed(self.db.get_round_info(guild_id, interaction.user.id)))


async def setup(client):
    await client.add_cog(Profile(client))
