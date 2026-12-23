"""Public scoreboard of running matches, served by the bot itself.

Enabled when WEB_PORT is set. GET / is the page, GET /api/live the JSON it polls.
Only Codeforces handles are shown, never Discord names or IDs.
"""
import json
import os
import time

from aiohttp import web

from data import dbconn
from utils import updation, challonge_link

db = dbconn.DbConn()
PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "live.html")
CACHE_SECONDS = 5
_cache = {"at": 0, "data": None}


def _problem(pid):
    contest, index = pid.split('/')
    found = db.get_problems(pid)
    return {"name": found[0].name if found else pid, "url": f"https://codeforces.com/contest/{contest}/problem/{index}"}


def _round_entry(r):
    users = list(map(int, r.users.split()))
    handles = {u: db.get_handle(r.guild, u) for u in users}
    ranks = updation.round_score(users, list(map(int, r.status.split())), list(map(int, r.times.split())))
    solves = db.get_round_solves(r.guild, r.users, r.time)
    points, ratings = list(map(int, r.points.split())), list(map(int, r.rating.split()))
    used = set()
    problems = []
    for i, pid in enumerate(r.problems.split()):
        entry = {"points": points[i], "rating": ratings[i], "solved_by": None, "name": None, "url": None}
        if pid != '0':
            entry.update(_problem(pid))
        else:
            # A solved problem is replaced by '0' in the round; find which solve it was
            for k, s in enumerate(solves):
                if k not in used and s.points == points[i] and s.rating == ratings[i]:
                    used.add(k)
                    entry.update(_problem(s.problem))
                    entry["solved_by"] = handles.get(s.user)
                    break
        problems.append(entry)
    kind = "Practice" if len(users) == 1 else ("Tournament" if r.tournament else "Round")
    return {"kind": kind, "start": r.time, "end": r.time + 60 * r.duration,
            "players": [{"handle": handles[u.id], "points": u.points, "rank": u.rank} for u in ranks],
            "problems": problems}


def _match_entry(m):
    h1, h2 = db.get_handle(m.guild, m.p1_id), db.get_handle(m.guild, m.p2_id)
    a, b = updation.match_score(m.status)
    problems = []
    for i, pid in enumerate(m.problems.split()):
        who = {'1': h1, '2': h2, '3': f"{h1} & {h2}"}.get(m.status[i])
        problems.append({"points": 100 * (i + 1), "rating": m.rating + 100 * i, "solved_by": who, **_problem(pid)})
    players = sorted([{"handle": h1, "points": a}, {"handle": h2, "points": b}], key=lambda p: -p["points"])
    for p in players:
        p["rank"] = 1 + sum(q["points"] > p["points"] for q in players)
    return {"kind": "Match", "start": m.time, "end": m.time + 60 * m.duration, "players": players, "problems": problems}


def _bracket():
    """Bracket from the saved Challonge copy. Never calls Challonge: the page is polled every few seconds."""
    if not challonge_link.enabled():
        return None
    players = db.get_challonge_players(challonge_link.tournament())

    def name_of(pid, challonge_name):
        discord_id = players.get(int(pid)) if pid else None
        return (db.get_handle(None, discord_id) if discord_id else None) or challonge_name
    info = challonge_link.summary(challonge_link.cached(), name_of, recent=12)
    if info:
        info.pop("waiting", None)
    return info


def live_data():
    now = time.time()
    if _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
        return _cache["data"]
    guild = os.environ.get("WEB_GUILD")
    guild = int(guild) if guild else None
    matches = [_round_entry(r) for r in db.get_all_rounds(guild)] + [_match_entry(m) for m in db.get_all_matches(guild)]
    # Tournament games first, then the ones ending soonest
    matches.sort(key=lambda x: (x["kind"] != "Tournament", x["end"]))
    data = {"now": int(now), "title": os.environ.get("WEB_TITLE") or "Live matches", "matches": matches,
            "bracket": _bracket()}
    _cache.update(at=now, data=data)
    return data


async def _api(request):
    return web.json_response(live_data(), headers={"Cache-Control": "no-store"})


async def _page(request):
    # The current data goes into the page, so it shows the matches before the first refresh.
    # "<" is escaped so no text in the data can close the script tag.
    with open(PAGE, encoding="utf-8") as f:
        html = f.read()
    initial = json.dumps(live_data()).replace("<", "\\u003c")
    html = html.replace("const INITIAL = null;", f"const INITIAL = {initial};", 1)
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


async def start():
    """Start the server if WEB_PORT is set. Returns the runner, or None."""
    port = os.environ.get("WEB_PORT")
    if not port:
        return None
    app = web.Application()
    app.router.add_get("/", _page)
    app.router.add_get("/api/live", _api)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, os.environ.get("WEB_HOST") or "127.0.0.1", int(port)).start()
    print(f"Live page on http://{os.environ.get('WEB_HOST') or '127.0.0.1'}:{port}/")
    return runner
