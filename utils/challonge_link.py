"""Link to a bracket run on challonge.com (API v2.1, OAuth).

The bracket is made and managed on the Challonge website. The bot reads it to show
the bracket in Discord and on the live page, and reports duel results to it.

Challonge's free plan allows 500 API requests a month, so every request is counted
in data/challonge/usage.json and refused once the monthly budget is used up.
Reads stop earlier than reports, keeping a reserve for reporting results.
The bracket is cached on disk and only re-read when it is stale and matches are
being played, or after the bot reported a result.

Settings (.env):
  CHALLONGE_TOURNAMENT     tournament URL slug, e.g. c0am8wja (feature off when unset)
  CHALLONGE_GUILD          Discord server the bracket belongs to
  CHALLONGE_CLIENT_ID / CHALLONGE_CLIENT_SECRET   Challonge Connect app
  CHALLONGE_REDIRECT_URI   the app's OAuth URL (default: the GitHub repo)
  CHALLONGE_MONTHLY_LIMIT  requests the bot may use a month (default 450)
  CHALLONGE_REPORT_RESERVE requests kept for reporting results (default 100)
  CHALLONGE_CACHE_MINUTES  how old the cached bracket may get while matches run (default 10)
"""
import asyncio
import json
import os
import time
from datetime import datetime, timezone

import aiohttp

API = "https://api.challonge.com/v2.1"
TOKEN_URL = "https://api.challonge.com/oauth/token"
STATE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "challonge")
TOKEN_FILE = os.path.join(STATE_DIR, "token.json")
USAGE_FILE = os.path.join(STATE_DIR, "usage.json")
CACHE_FILE = os.path.join(STATE_DIR, "bracket.json")
SCOPES = "me tournaments:read matches:read matches:write participants:read"

_lock = asyncio.Lock()


def _seed_from_env():
    """On hosts without a persistent disk, start from state passed in env vars.

    CHALLONGE_TOKEN_JSON / CHALLONGE_USAGE_JSON hold the contents of token.json and
    usage.json. They are only used when the file does not exist yet, so a token
    the bot refreshed itself is never overwritten.
    """
    for var, path in (("CHALLONGE_TOKEN_JSON", TOKEN_FILE), ("CHALLONGE_USAGE_JSON", USAGE_FILE)):
        value = os.environ.get(var)
        if not value or os.path.exists(path):
            continue
        try:
            json.loads(value)
        except ValueError:
            print(f"{var} is not valid JSON, ignoring it")
            continue
        os.makedirs(STATE_DIR, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(value)


_seed_from_env()


def _env_int(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def tournament():
    return (os.environ.get("CHALLONGE_TOURNAMENT") or "").strip() or None


def guild_id():
    g = os.environ.get("CHALLONGE_GUILD")
    return int(g) if g else None


def enabled(guild=None):
    """True when a Challonge bracket is configured (for this server, if one is given)."""
    if not tournament() or not os.path.exists(TOKEN_FILE):
        return False
    return guild is None or guild_id() is None or int(guild) == guild_id()


def redirect_uri():
    return os.environ.get("CHALLONGE_REDIRECT_URI") or "https://github.com/Nightwings24/LockOut-Bot"


def _read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path, data, private=False):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ---------------------------------------------------------------- request budget

def _month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def usage():
    """(requests used this month, monthly limit)."""
    u = _read(USAGE_FILE, {})
    used = u.get("count", 0) if u.get("month") == _month() else 0
    return used, _env_int("CHALLONGE_MONTHLY_LIMIT", 450)


def _can_spend(purpose, n=1):
    used, limit = usage()
    if purpose == "report":
        return used + n <= limit
    return used + n <= limit - _env_int("CHALLONGE_REPORT_RESERVE", 100)


def _spend(n=1):
    used, _ = usage()
    _write(USAGE_FILE, {"month": _month(), "count": used + n})


def _exhaust():
    """Challonge said 429: treat this month's budget as used up."""
    _, limit = usage()
    _write(USAGE_FILE, {"month": _month(), "count": limit})


class BudgetError(Exception):
    pass


class ChallongeError(Exception):
    pass


# ---------------------------------------------------------------- OAuth token

async def _token_request(session, params):
    params = dict(params, client_id=os.environ.get("CHALLONGE_CLIENT_ID", ""),
                  client_secret=os.environ.get("CHALLONGE_CLIENT_SECRET", ""), redirect_uri=redirect_uri())
    async with session.post(TOKEN_URL, data=params) as r:
        body = await r.json(content_type=None)
        if r.status != 200 or "access_token" not in body:
            raise ChallongeError(f"Challonge login failed ({r.status}): {body.get('error_description') or body.get('error') or body}")
    body["expires_at"] = int(body.get("created_at") or time.time()) + int(body.get("expires_in") or 0)
    _write(TOKEN_FILE, body, private=True)
    return body


async def save_code(code):
    """Exchange an OAuth authorization code for a token and store it (used by scripts/challonge_auth.py)."""
    async with aiohttp.ClientSession() as session:
        return await _token_request(session, {"grant_type": "authorization_code", "code": code})


async def _access_token(session):
    tok = _read(TOKEN_FILE, None)
    if not tok:
        raise ChallongeError("Challonge is not authorized. Run scripts/challonge_auth.py.")
    # Renew a day early; the token lasts a week
    if tok.get("expires_at", 0) - time.time() < 86400 and tok.get("refresh_token"):
        tok = await _token_request(session, {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
    return tok["access_token"]


def can_report():
    """The stored Challonge login includes permission to write match results."""
    return "matches:write" in (_read(TOKEN_FILE, {}) or {}).get("scope", "").split()


# ---------------------------------------------------------------- requests

async def _call(method, path, purpose, body=None):
    if not _can_spend(purpose):
        used, limit = usage()
        raise BudgetError(f"Challonge request budget reached ({used}/{limit} this month).")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        headers = {"Authorization": f"Bearer {await _access_token(session)}", "Authorization-Type": "v2",
                   "Content-Type": "application/vnd.api+json", "Accept": "application/json"}
        _spend()
        async with session.request(method, API + path, headers=headers,
                                   data=json.dumps(body) if body is not None else None) as r:
            data = await r.json(content_type=None) if r.content_length != 0 else {}
            if r.status == 429:
                _exhaust()
                raise BudgetError("Challonge says this month's request limit is used up.")
            if r.status >= 400:
                raise ChallongeError(f"Challonge {method} {path} failed ({r.status}): {data.get('errors', data) if isinstance(data, dict) else data}")
            return data


# ---------------------------------------------------------------- bracket cache

def cached():
    return _read(CACHE_FILE, None)


def _participants_from(data):
    people = {}
    for p in data.get("data", []):
        a = p["attributes"]
        name = a.get("name") or a.get("username") or str(p["id"])
        people[str(p["id"])] = name
        # Group-stage matches refer to players by a different id
        for g in a.get("group_player_ids") or []:
            people[str(g)] = name
    return people


def _matches_from(data):
    out = []
    for m in data.get("data", []):
        a = m["attributes"]
        sides = [{"id": str(x["participant_id"]), "score": (x.get("scores") or [None])[0]}
                 for x in a.get("points_by_participant") or [] if x.get("participant_id") is not None]
        out.append({"id": str(m["id"]), "identifier": a.get("identifier"), "round": a.get("round"),
                    "state": a.get("state"), "players": [s["id"] for s in sides],
                    "scores": [s["score"] for s in sides], "winner": str(a["winner_id"]) if a.get("winner_id") else None,
                    "updated": (a.get("timestamps") or {}).get("updated_at")})
    return out


async def refresh(purpose="read", with_participants=None):
    """Re-read the bracket from Challonge. Matches cost 1 request; tournament and participants 1 each,
    read only the first time or when asked (players rarely change once the bracket has started)."""
    slug = tournament()
    async with _lock:
        cache = cached() or {}
        if with_participants is None:
            with_participants = "participants" not in cache or cache.get("slug") != slug
        if with_participants:
            t = await _call("GET", f"/tournaments/{slug}.json", purpose)
            a = t["data"]["attributes"]
            cache["tournament"] = {"name": a.get("name"), "state": a.get("state"),
                                   "url": a.get("full_challonge_url") or f"https://challonge.com/{slug}",
                                   "type": a.get("tournament_type")}
            cache["participants"] = _participants_from(
                await _call("GET", f"/tournaments/{slug}/participants.json?per_page=500", purpose))
        cache["matches"] = _matches_from(await _call("GET", f"/tournaments/{slug}/matches.json?per_page=500", purpose))
        cache.update(slug=slug, fetched_at=int(time.time()), dirty=False)
        _write(CACHE_FILE, cache)
        return cache


def is_stale():
    cache = cached()
    if not cache or cache.get("slug") != tournament() or cache.get("dirty"):
        return True
    return time.time() - cache.get("fetched_at", 0) > 60 * _env_int("CHALLONGE_CACHE_MINUTES", 10)


async def get_bracket(force=False):
    """Cached bracket; re-read only when forced or stale, and only within the read budget."""
    cache = cached()
    if force or cache is None or cache.get("slug") != tournament():
        return await refresh()
    if is_stale() and _can_spend("read", 1):
        try:
            return await refresh()
        except (BudgetError, ChallongeError, aiohttp.ClientError, asyncio.TimeoutError):
            return cache
    return cache


async def refresh_if_playing(playing):
    """Scheduled job: keep the cache fresh while matches are running, or after a report.
    Costs nothing when the bracket is idle."""
    if not enabled():
        return
    cache = cached()
    if cache and not cache.get("dirty") and not playing:
        return
    if is_stale() and _can_spend("read", 1):
        await refresh()


def mark_dirty():
    cache = cached()
    if cache:
        cache["dirty"] = True
        _write(CACHE_FILE, cache)


# ---------------------------------------------------------------- results

def find_open_match(cache, pid1, pid2):
    for m in cache.get("matches", []):
        if m["state"] == "open" and set(m["players"]) == {str(pid1), str(pid2)}:
            return m
    return None


async def report(match, winner_pid, winner_score, loser_pid, loser_score):
    """Send a finished match to Challonge: scores, winner advances."""
    slug = tournament()
    body = {"data": {"type": "Match", "attributes": {"match": [
        {"participant_id": str(winner_pid), "score_set": str(winner_score), "rank": 1, "advancing": True},
        {"participant_id": str(loser_pid), "score_set": str(loser_score), "rank": 2, "advancing": False},
    ], "tie": False}}}
    await _call("PUT", f"/tournaments/{slug}/matches/{match['id']}.json", "report", body)
    # Update the cached copy right away; the next refresh picks up the newly opened matches
    async with _lock:
        cache = cached() or {}
        for m in cache.get("matches", []):
            if m["id"] == match["id"]:
                m["state"] = "complete"
                m["winner"] = str(winner_pid)
                m["scores"] = [winner_score if p == str(winner_pid) else loser_score for p in m["players"]]
                m["updated"] = datetime.now(timezone.utc).isoformat()
        cache["dirty"] = True
        _write(CACHE_FILE, cache)


# ---------------------------------------------------------------- display

def round_label(r):
    if r is None:
        return ""
    return f"Winners R{r}" if r > 0 else f"Losers R{-r}"


def summary(cache, name_of, recent=8):
    """Bracket summary for Discord and the live page.
    name_of(participant_id, challonge_name) -> display name."""
    if not cache:
        return None
    people = cache.get("participants", {})
    name = lambda pid: name_of(pid, people.get(pid, "?"))
    open_, done, waiting = [], [], []
    for m in cache.get("matches", []):
        players = [name(p) for p in m["players"]]
        entry = {"id": m["identifier"], "round": round_label(m["round"]), "players": players}
        if m["state"] == "open":
            open_.append(entry)
        elif m["state"] == "complete":
            entry["scores"] = m["scores"]
            entry["winner"] = name(m["winner"]) if m.get("winner") else None
            entry["updated"] = m.get("updated") or ""
            done.append(entry)
        elif m["state"] == "pending" and len(players) == 1:
            waiting.append(entry)
    order = lambda e: (abs(int(e["round"].split("R")[-1])) if e["round"] else 0, e["id"])
    open_.sort(key=order)
    done.sort(key=lambda e: e["updated"], reverse=True)
    t = cache.get("tournament", {})
    return {"name": t.get("name"), "url": t.get("url"), "state": t.get("state"),
            "open": open_, "recent": done[:recent], "completed": len(done), "waiting": waiting,
            "fetched_at": cache.get("fetched_at")}
