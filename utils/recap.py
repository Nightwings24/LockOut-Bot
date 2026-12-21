"""Match recap: a timeline of solves and a chart of points over time, posted when a round ends."""
import io

import discord
from matplotlib.figure import Figure

from data import dbconn

db = dbconn.DbConn()


def _clock(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _chart(round_info, solves, handles):
    """PNG of each player's points against minutes since the start. Uses the Figure API (no pyplot),
    which is safe to run in a worker thread."""
    fig = Figure(figsize=(7, 3.5), dpi=110)
    ax = fig.subplots()
    end_minute = max([round_info.duration] + [(s.time - round_info.time) / 60 for s in solves])
    for user in map(int, round_info.users.split()):
        xs, ys, total = [0], [0], 0
        for s in solves:
            if s.user == user:
                xs.append((s.time - round_info.time) / 60)
                ys.append(total)
                total += s.points
                xs.append((s.time - round_info.time) / 60)
                ys.append(total)
        xs.append(end_minute)
        ys.append(total)
        ax.plot(xs, ys, linewidth=2, label=f"{handles[user]} ({total})")
    ax.set_xlabel("Minutes")
    ax.set_ylabel("Points")
    ax.set_xlim(0, end_minute)
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    buf.seek(0)
    return buf


def build_recap(round_info):
    """Returns (embed, png bytes) for a finished round, or (None, None) if nobody solved anything."""
    solves = db.get_round_solves(round_info.guild, round_info.users, round_info.time)
    if not solves:
        return None, None
    handles = {u: db.get_handle(round_info.guild, u) for u in map(int, round_info.users.split())}
    lines = []
    for s in solves:
        contest, index = s.problem.split('/')
        name = db.get_problems(s.problem)
        name = name[0].name if name else s.problem
        lines.append(f"`{_clock(s.time - round_info.time)}` **{handles.get(s.user, s.user)}** +{s.points} "
                     f"[{name}](https://codeforces.com/contest/{contest}/problem/{index}) ({s.rating})")
    embed = discord.Embed(description="\n".join(lines)[:4000], color=discord.Color.teal())
    embed.set_author(name="Match recap")
    embed.set_image(url="attachment://recap.png")
    return embed, _chart(round_info, solves, handles)
