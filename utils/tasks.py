import os
import discord
import time
import traceback
import asyncio
import math
import subprocess

from datetime import date
from operator import itemgetter

from data import dbconn
from constants import BACKUP_DIR
from utils import updation, discord_, elo, cf_api, tournament_helper, challonge_api, fairness, recap, challonge_link
from constants import FAST_SOLVE_ALERTS


db = dbconn.DbConn()
cf = cf_api.CodeforcesAPI()
api = None

# Codeforces outage handling. If every Codeforces request in an update cycle fails for longer than
# CF_OUTAGE_ALERT_AFTER seconds, players are warned and the lost time is added back on recovery.
CF_OUTAGE_ALERT_AFTER = 120
cf_status = {"down_since": None, "alerted": False, "failed": False, "succeeded": False}


def is_cf_outage_error(error):
    error = str(error).lower()
    return "api error" in error or "limit exceeded" in error


def note_cf_result(resp):
    """Record whether a Codeforces call worked. Returns True if the failure looks like an outage."""
    if resp[0]:
        cf_status["succeeded"] = True
        return False
    if is_cf_outage_error(resp[1]):
        cf_status["failed"] = True
        return True
    return False


async def notify_ongoing(client, message):
    channels = {m.channel for m in db.get_all_matches()} | {r.channel for r in db.get_all_rounds()}
    for channel_id in channels:
        channel = client.get_channel(channel_id)
        if channel:
            try:
                await channel.send(embed=discord.Embed(description=message, color=discord.Color.orange()))
            except discord.HTTPException:
                pass
    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
    await logging_channel.send(message)


async def recover_from_cf_outage(client):
    """Called before an update cycle. If an announced outage has ended, give the lost time back
    before any match is checked, so nothing ends early because of the outage."""
    if not cf_status["alerted"]:
        return
    probe = await cf.check_handle("tourist")
    if not probe[0] and is_cf_outage_error(probe[1]):
        return
    minutes = max(1, math.ceil((time.time() - cf_status["down_since"]) / 60))
    db.extend_all_ongoing(minutes)
    cf_status.update(down_since=None, alerted=False)
    await notify_ongoing(client, f"Codeforces is responding again. **{minutes} minute(s)** have been added to every ongoing match.")


async def check_cf_outage(client):
    """Called after an update cycle with what the cycle saw."""
    now = time.time()
    if cf_status["failed"] and not cf_status["succeeded"]:
        if cf_status["down_since"] is None:
            cf_status["down_since"] = now
        elif not cf_status["alerted"] and now - cf_status["down_since"] >= CF_OUTAGE_ALERT_AFTER:
            cf_status["alerted"] = True
            await notify_ongoing(client, f"Codeforces has not been responding since <t:{int(cf_status['down_since'])}:t>. "
                                         "Match clocks are paused: the lost time will be added back when it recovers.")
    elif cf_status["succeeded"] and not cf_status["alerted"]:
        cf_status["down_since"] = None
    cf_status["failed"] = cf_status["succeeded"] = False


async def update_matches(client):
    matches = db.get_all_matches()
    for match in matches:
        try:
            # updates, over, match_status
            guild = client.get_guild(match.guild)
            resp = await updation.update_match(match)
            if note_cf_result(resp):
                continue
            if not resp[0]:
                logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
                await logging_channel.send(f"Error while updating matches: {resp[1]}")
                continue
            resp = resp[1]
            channel = client.get_channel(match.channel)
            if resp[1] or len(resp[0]) > 0:
                mem1, mem2 = await discord_.fetch_member(guild, match.p1_id), \
                             await discord_.fetch_member(guild, match.p2_id)
                await channel.send(
                    f"{mem1.mention} {mem2.mention}, there is an update in standings!")

            for x in resp[0]:
                await channel.send(embed=discord.Embed(
                    description=f"{' '.join([(await discord_.fetch_member(guild, m)).mention for m in x[1]])} has solved problem worth {x[0] * 100} points",
                    color=discord.Color.blue()))

            if not resp[1] and len(resp[0]) > 0:
                await channel.send(
                    embed=discord_.match_problems_embed(db.get_match_info(guild.id, match.p1_id)))

            if resp[1]:
                a, b = updation.match_score(resp[2])
                p1_rank, p2_rank = 1 if a >= b else 2, 1 if b >= a else 2
                ranklist = []
                ranklist.append([await discord_.fetch_member(guild, match.p1_id), p1_rank,
                                 db.get_match_rating(guild.id, match.p1_id)[-1]])
                ranklist.append([await discord_.fetch_member(guild, match.p2_id), p2_rank,
                                 db.get_match_rating(guild.id, match.p2_id)[-1]])
                ranklist = sorted(ranklist, key=itemgetter(1))
                res = elo.calculateChanges(ranklist)

                db.add_rating_update(guild.id, match.p1_id, res[match.p1_id][0])
                db.add_rating_update(guild.id, match.p2_id, res[match.p2_id][0])
                db.delete_match(match.guild, match.p1_id)
                db.add_to_finished(match, resp[2])

                embed = discord.Embed(color=discord.Color.dark_magenta())
                pos, name, ratingChange = '', '', ''
                for user in ranklist:
                    pos += f"{':first_place:' if user[1] == 1 else ':second_place:'}\n"
                    name += f"{user[0].mention}\n"
                    ratingChange += f"{res[user[0].id][0]} (**{'+' if res[user[0].id][1] >= 0 else ''}{res[user[0].id][1]}**)\n"
                embed.add_field(name="Position", value=pos)
                embed.add_field(name="User", value=name)
                embed.add_field(name="Rating changes", value=ratingChange)
                embed.set_author(name=f"Match over! Final standings\nScore: {a}-{b}")
                await channel.send(embed=embed)
                order = sorted([(match.p1_id, a, p1_rank), (match.p2_id, b, p2_rank)], key=lambda x: x[2])
                await report_to_challonge(client, guild.id, channel, order)
        except Exception as e:
            logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
            await logging_channel.send(f"Error while updating matches: ```{traceback.format_exc()[-1800:]}```")


async def report_to_challonge(client, guild_id, channel, players):
    """Send a finished 1v1 to the Challonge bracket, if both players are in it and have an open match.
    players: [(discord_id, points, rank)], best first."""
    if len(players) != 2 or not challonge_link.enabled(guild_id):
        return
    slug = challonge_link.tournament()
    try:
        by_discord = {d: p for p, d in db.get_challonge_players(slug).items()}
        (w, w_points, w_rank), (l, l_points, l_rank) = players
        if w not in by_discord or l not in by_discord:
            return   # not a bracket game
        if not challonge_link.can_report():
            await channel.send("The bot is not allowed to write results to Challonge yet. Organisers, record it by hand.")
            return
        cache = challonge_link.cached() or await challonge_link.get_bracket()
        match = challonge_link.find_open_match(cache, by_discord[w], by_discord[l])
        if match is None:
            # The bracket may have moved on since the last read
            match = challonge_link.find_open_match(await challonge_link.refresh(), by_discord[w], by_discord[l])
        if match is None:
            await channel.send("No open Challonge match between these two players, so the result was not sent. "
                               "Organisers, record it on Challonge if it counts.")
            return
        if db.challonge_reported(slug, int(match["id"])):
            return
        if w_rank == l_rank:
            await channel.send("The match is a full draw, so nothing was sent to Challonge. "
                               "Organisers: replay it with `/tournament void @player replay:True`.")
            await _alert(client, f"Draw in Challonge match {match['identifier']} (<@{w}> vs <@{l}>); not reported.")
            return
        await challonge_link.report(match, by_discord[w], w_points, by_discord[l], l_points)
        db.add_challonge_report(slug, int(match["id"]))
        await channel.send(f"Result sent to Challonge (match {match['identifier']}): "
                           f"**{db.get_handle(guild_id, w)}** wins {w_points}-{l_points}.")
    except challonge_link.BudgetError as e:
        await channel.send(f"Could not send the result to Challonge: {e} Organisers, record it by hand.")
        await _alert(client, f"Challonge budget: {e}")
    except Exception:
        await channel.send("Could not send the result to Challonge. Organisers, record it by hand.")
        await _alert(client, f"Challonge report failed: ```{traceback.format_exc()[-1500:]}```")


async def refresh_bracket():
    """Keep the saved Challonge bracket fresh while matches run there. Idle brackets cost no requests."""
    guild = challonge_link.guild_id()
    playing = bool(db.get_all_rounds(guild) or db.get_all_matches(guild))
    try:
        await challonge_link.refresh_if_playing(playing)
    except Exception:
        pass


async def _alert(client, text):
    try:
        channel = await client.fetch_channel(os.environ.get("ALERT_CHANNEL") or os.environ.get("LOGGING_CHANNEL"))
        await channel.send(text)
    except Exception:
        pass


async def record_solves(client, round_info, solves):
    """Store each new solve and privately flag unusually fast ones to organisers."""
    last = dict(zip(map(int, round_info.users.split()), map(int, round_info.times.split())))
    for solve in sorted(solves, key=lambda s: s["time"]):
        db.add_solve(round_info.guild, round_info.users, round_info.time, solve)
        # Time since this player's previous solve in the match, or since the start
        since = last.get(solve["user"]) or round_info.time
        last[solve["user"]] = solve["time"]
        minutes = max(0, solve["time"] - since) / 60
        if not FAST_SOLVE_ALERTS or len(round_info.users.split()) < 2:
            continue
        info = db.get_handle_info(round_info.guild, solve["user"])
        player_rating = info[3] if info else 0
        if not fairness.is_fast_solve(solve["rating"], player_rating, minutes):
            continue
        contest, index = solve["problem"].split('/')
        handle = info[2] if info else str(solve["user"])
        name = db.get_problems(solve["problem"])
        name = name[0].name if name else solve["problem"]
        msg = (f"**Fast solve** in the match of {' '.join(f'<@{u}>' for u in round_info.users.split())}: "
               f"**{handle}** (rating {player_rating}) solved [{name}](https://codeforces.com/contest/{contest}/problem/{index}) "
               f"(rating {solve['rating']}) in **{int(minutes)} min {int(minutes * 60) % 60} s**; "
               f"about {round(fairness.expected_minutes(solve['rating']))} min is typical. Not proof of anything, just worth a look.")
        if solve["submission"]:
            msg += f"\n[View submission](https://codeforces.com/contest/{contest}/submission/{solve['submission']})"
        channel_id = os.environ.get("ALERT_CHANNEL") or os.environ.get("LOGGING_CHANNEL")
        try:
            channel = await client.fetch_channel(channel_id)
            await channel.send(embed=discord.Embed(description=msg, color=discord.Color.red()))
        except discord.HTTPException:
            pass


async def update_rounds(client):
    rounds = db.get_all_rounds()
    global api
    if api is None:
        api = challonge_api.ChallongeAPI(client)
    for round in rounds:
        try:
            guild = client.get_guild(round.guild)
            resp = await updation.update_round(round)
            if note_cf_result(resp):
                continue
            if not resp[0]:
                logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
                await logging_channel.send(f"Error while updating rounds: {resp[1]}")
                continue
            resp = resp[1]
            if resp[3]:
                await record_solves(client, round, resp[3])
            channel = client.get_channel(round.channel)

            if resp[2] or resp[1]:
                await channel.send(
                    f"{' '.join([(await discord_.fetch_member(guild, int(m))).mention for m in round.users.split()])} there is an update in standings")

            for i in range(len(resp[0])):
                if len(resp[0][i]):
                    await channel.send(embed=discord.Embed(
                        description=f"{' '.join([(await discord_.fetch_member(guild, m)).mention for m in resp[0][i]])} has solved problem worth **{round.points.split()[i]}** points",
                        color=discord.Color.blue()))

            if not resp[1] and resp[2]:
                new_info = db.get_round_info(round.guild, round.users)
                await channel.send(embed=discord_.round_problems_embed(new_info))

            if resp[1]:
                round_info = db.get_round_info(round.guild, round.users)
                ranklist = updation.round_score(list(map(int, round_info.users.split())),
                                                list(map(int, round_info.status.split())),
                                                list(map(int, round_info.times.split())))
                solo = len(ranklist) == 1
                if solo:
                    # Practice: no rating change
                    current = db.get_match_rating(round_info.guild, ranklist[0].id)[-1]
                    eloChanges = {ranklist[0].id: [current, 0]}
                else:
                    eloChanges = elo.calculateChanges([[(await discord_.fetch_member(guild, user.id)), user.rank,
                                                        db.get_match_rating(round_info.guild, user.id)[-1]] for user in
                                                       ranklist])
                    for id in list(map(int, round_info.users.split())):
                        db.add_rating_update(round_info.guild, id, eloChanges[id][0])

                db.delete_round(round_info.guild, round_info.users)
                db.add_to_finished_rounds(round_info)

                embed = discord.Embed(color=discord.Color.dark_magenta())
                pos, name, ratingChange = '', '', ''
                for user in ranklist:
                    handle = db.get_handle(round_info.guild, user.id)
                    emojis = [":first_place:", ":second_place:", ":third_place:"]
                    pos += f"{emojis[user.rank - 1] if user.rank <= len(emojis) else str(user.rank)} **{user.points}**\n"
                    name += f"[{handle}](https://codeforces.com/profile/{handle})\n"
                    ratingChange += f"{eloChanges[user.id][0]} (**{'+' if eloChanges[user.id][1] >= 0 else ''}{eloChanges[user.id][1]}**)\n"
                embed.add_field(name="Position", value=pos)
                embed.add_field(name="User", value=name)
                embed.add_field(name="Rating changes", value=ratingChange)
                embed.set_author(name="Practice over!" if solo else "Round over! Final standings")
                if len(ranklist) >= 2:
                    top, second = ranklist[0], ranklist[1]
                    top_handle, second_handle = db.get_handle(round_info.guild, top.id), db.get_handle(round_info.guild, second.id)
                    if top.rank == second.rank:
                        result = f"Result: draw, {top_handle} {top.points} - {second.points} {second_handle}"
                    else:
                        result = f"Result: {top_handle} wins {top.points} - {second.points} against {second_handle}"
                        if top.points == second.points:
                            result += " (equal points, decided by time of last solve)"
                    embed.set_footer(text=result)
                await channel.send(embed=embed)

                try:
                    recap_embed, chart = await asyncio.to_thread(recap.build_recap, round_info)
                    if recap_embed:
                        await channel.send(embed=recap_embed, file=discord.File(chart, filename="recap.png"))
                except Exception:
                    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
                    await logging_channel.send(f"Could not post match recap: ```{traceback.format_exc()[-1800:]}```")

                if len(ranklist) == 2 and not db.get_tournament_info(round_info.guild):
                    await report_to_challonge(client, round_info.guild, channel,
                                              [(u.id, u.points, u.rank) for u in ranklist])

                if round_info.tournament == 1:
                    tournament_info = db.get_tournament_info(round_info.guild)
                    if not tournament_info or tournament_info.status != 2:
                        continue
                    if ranklist[1].rank == 1 and tournament_info.type != 2:
                        await discord_.send_message(channel, "Since the round ended in a draw, you will have to compete again for it to be counted in the tournament")
                    else:
                        res = await tournament_helper.validate_match(round_info.guild, ranklist[0].id, ranklist[1].id, api, db)
                        if not res[0]:
                            await discord_.send_message(channel, res[1] + "\n\nIf you think this is a mistake, type `.tournament forcewin <handle>` to grant victory to a user")
                        else:
                            draw = True if ranklist[1].rank == 1 else False
                            scores = f"{ranklist[0].points}-{ranklist[1].points}" if res[1]['player1'] == res[1][ranklist[0].id] else f"{ranklist[1].points}-{ranklist[0].points}"
                            match_resp = await api.post_match_results(res[1]['tournament_id'], res[1]['match_id'], scores, res[1][ranklist[0].id] if not draw else "tie")
                            if not match_resp or 'errors' in match_resp:
                                await discord_.send_message(channel, "Some error occurred while validating tournament match. \n\nType `.tournament forcewin <handle>` to grant victory to a user manually")
                                if match_resp and 'errors' in match_resp:
                                    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
                                    await logging_channel.send(f"Error while validating tournament rounds: {match_resp['errors']}")
                                continue
                            winner_handle = db.get_handle(round_info.guild, ranklist[0].id)
                            await discord_.send_message(channel, f"{f'Congrats **{winner_handle}** for qualifying to the next round. :tada:' if not draw else 'The round ended in a draw!'}\n\nTo view the list of future tournament rounds, type `.tournament matches`")
                            if await tournament_helper.validate_tournament_completion(round_info.guild, api, db):
                                await api.finish_tournament(res[1]['tournament_id'])
                                await asyncio.sleep(3)
                                winner_handle = await tournament_helper.get_winner(res[1]['tournament_id'], api)
                                await channel.send(embed=tournament_helper.tournament_over_embed(round_info.guild, winner_handle, db))
                                db.add_to_finished_tournaments(db.get_tournament_info(round_info.guild), winner_handle)
                                db.delete_tournament(round_info.guild)

        except Exception as e:
            logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
            await logging_channel.send(f"Error while updating rounds: ```{traceback.format_exc()[-1800:]}```")


async def create_backup(client):
    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
    await logging_channel.send("Attempting to take backup...")
    try:
        if not os.path.isdir(BACKUP_DIR):
            os.mkdir(BACKUP_DIR)
        filename = f"lockout_backup_{date.today().strftime('%d_%m_%y')}_{int(time.time())}"
        # Password goes through the environment, not the command line, so it is not visible in the process list
        env = dict(os.environ, PGPASSWORD=os.environ.get('DB_PASSWORD', ''))
        result = await asyncio.to_thread(
            subprocess.run,
            ["pg_dump", "-h", os.environ.get("DB_HOST") or "127.0.0.1", "-p", os.environ.get("DB_PORT") or "5432", "-U", os.environ.get('DB_USERNAME', ''),
             "-d", os.environ.get('DB_NAME', ''), "-f", os.path.join(BACKUP_DIR, f"{filename}.bak")],
            env=env, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {result.stderr.strip()}")
        await logging_channel.send("Backup taken successfully")
    except Exception as e:
        await logging_channel.send(f"Failed to take backup: ```{traceback.format_exc()[-1800:]}```")


async def update_ratings(client):
    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
    await logging_channel.send("Attempting to update ratings...")
    try:
        handles = [x[2] for x in db.get_all_handles()]
        handles = list(set(handles))

        CHAR_LIMIT = 3000

        segments = []
        curr = []
        c = 0

        for handle in handles:
            if len(handle) + c > CHAR_LIMIT:
                segments.append(curr)
                curr = []
                c = 0
            curr.append(handle)
            c += len(handle)

        segments.append(curr)

        for segment in segments:
            data = await cf.get_user_info({'handles': ';'.join(segment)})
            for user in data:
                db.update_cf_rating(user['handle'], user['rating'] if 'rating' in user else 0)

        await logging_channel.send("Ratings updated successfully")
    except Exception as e:
        await logging_channel.send(f"Error while updating ratings: ```{traceback.format_exc()[-1800:]}```")


def isNonStandard(contest_name):
    names = [
        'wild', 'fools', 'unrated', 'surprise', 'unknown', 'friday', 'q#', 'testing',
        'marathon', 'kotlin', 'onsite', 'experimental', 'abbyy']
    for x in names:
        if x in contest_name.lower():
            return True
    return False


async def update_problemset(client):
    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
    await logging_channel.send("Attempting to update problemset...")

    contest_id = {x[0] for x in db.get_contests_id()}
    problem_id = {x.id for x in db.get_problems()}
    contest_list = await cf.get_contest_list()
    problem_list = await cf.get_problem_list()

    mapping = {}

    con_cnt, prob_cnt = 0, 0

    try:
        for contest in contest_list:
            mapping[contest['id']] = contest['name']
            if contest['id'] not in contest_id and contest['phase'] == "FINISHED" and not isNonStandard(contest['name']):
                con_cnt += 1
                db.add_contest(contest['id'], contest['name'])

        # After new contests are inserted, so they get a start time too
        db.set_contest_start_times([(c.get('startTimeSeconds'), c['id']) for c in contest_list if c.get('startTimeSeconds')])
        new_problems = []
        for problem in problem_list:
            if problem['contestId'] in mapping and not isNonStandard(mapping[problem['contestId']]) and 'rating' in problem and problem['contestId'] not in problem_id:
                new_problems.append((problem['contestId'], problem['index'], problem['name'], problem['type'], problem['rating']))
        # One transaction for the whole batch (~10k rows on a fresh database); non-English names are skipped
        prob_cnt = db.add_problems(new_problems)
        await logging_channel.send(f"Problemset Updated, added {con_cnt} new contests and {prob_cnt} new problems")
    except Exception as e:
        await logging_channel.send(f"Error while updating problemset: ```{traceback.format_exc()[-1800:]}```")
