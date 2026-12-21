import aiohttp
import asyncio
import os
import re
import time

from collections import namedtuple

# Shared by every CodeforcesAPI instance: one HTTP session, and a gap between requests so the
# bot stays under the Codeforces API call limit however many matches are running.
CF_API_MIN_INTERVAL = float(os.environ.get("CF_API_MIN_INTERVAL") or 0.5)
CF_API_TIMEOUT = 30
_session = None
_lock = None
_last_request = 0.0

# Full submission lists, kept so a new pick only fetches the latest submissions.
# handle (lower case) -> list of Problem, newest first
_status_cache = {}
STATUS_CACHE_MAX = 200
STATUS_TOP_UP = 100

Problem = namedtuple('Problem', 'id index name type rating sub_time verdict sub_id')


def _parse_submissions(result):
    data = []
    for x in result:
        y = x['problem']
        # Keep submissions to unrated problems too (gym, unrated copies of a problem): a player
        # who tried a problem anywhere must not get it again under another contest ID
        data.append(Problem(y.get('contestId'), y['index'], y['name'], y.get('type'), y.get('rating'),
                            x['creationTimeSeconds'], x.get('verdict'), x.get('id')))
    return data


async def _get_session():
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=CF_API_TIMEOUT))
    return _session


async def close_session():
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
    _session = None


class CodeforcesAPI:
    def __init__(self):
        pass

    async def api_response(self, url, params=None):
        global _lock, _last_request
        if _lock is None:
            _lock = asyncio.Lock()
        response = None
        try:
            for attempt in range(5):
                async with _lock:
                    wait = _last_request + CF_API_MIN_INTERVAL - time.monotonic()
                    if wait > 0:
                        await asyncio.sleep(wait)
                    _last_request = time.monotonic()
                    session = await _get_session()
                    async with session.get(url, params=params) as resp:
                        if resp.status == 503:
                            response = {'status': "FAILED", 'comment': "limit exceeded"}
                        else:
                            response = await resp.json(content_type=None)
                if response['status'] == 'FAILED' and 'limit exceeded' in response['comment'].lower():
                    # Back off: 1, 2, 4, 8 seconds
                    await asyncio.sleep(2 ** attempt)
                else:
                    return response
            return response
        except Exception:
            return None

    async def check_handle(self, handle):
        url = f"https://codeforces.com/api/user.info?handles={handle}"
        response = await self.api_response(url)
        if not response:
            return [False, "Codeforces API Error"]
        if response["status"] != "OK":
            return [False, response["comment"]]
        else:
            return [True, response["result"][0]]

    async def get_contest_list(self):
        url = "https://codeforces.com/api/contest.list"
        response = await self.api_response(url)
        if not response:
            return False
        else:
            return response['result']

    async def get_problem_list(self):
        url = "https://codeforces.com/api/problemset.problems"
        response = await self.api_response(url)
        if not response:
            return False
        else:
            return response['result']['problems']

    async def get_user_problems(self, handle, count=None):
        url = f"https://codeforces.com/api/user.status?handle={handle}"
        if count:
            url += f"&from=1&count={count}"
        response = await self.api_response(url)
        if not response:
            return [False, "CF API Error"]
        if response['status'] != 'OK':
            return [False, response['comment']]
        try:
            return [True, _parse_submissions(response['result'])]
        except Exception as e:
            return [False, str(e)]

    async def get_all_user_problems(self, handle):
        """Every submission of a handle. After the first call only the latest submissions are
        fetched and merged in; the full list is fetched again if too many are new to merge safely."""
        key = handle.lower()
        cached = _status_cache.get(key)
        if cached:
            recent = await self.get_user_problems(handle, STATUS_TOP_UP)
            if not recent[0]:
                return recent
            known = {p.sub_id for p in cached}
            new = [p for p in recent[1] if p.sub_id not in known]
            if len(new) < len(recent[1]) or not recent[1]:
                # Overlap with the cache, so nothing was missed. Refresh submissions that were still
                # being judged when cached by putting the recent ones first.
                recent_ids = {p.sub_id for p in recent[1]}
                merged = recent[1] + [p for p in cached if p.sub_id not in recent_ids]
                _status_cache[key] = merged
                return [True, merged]
        resp = await self.get_user_problems(handle)
        if resp[0]:
            if len(_status_cache) >= STATUS_CACHE_MAX and key not in _status_cache:
                _status_cache.pop(next(iter(_status_cache)))
            _status_cache[key] = resp[1]
        return resp

    async def get_rating(self, handle):
        url = f"https://codeforces.com/api/user.info?handles={handle}"
        response = await self.api_response(url)
        if response is None:
            return None
        if 'rating' in response["result"][0]:
            return response["result"][0]["rating"]
        else:
            return 0

    async def get_first_name(self, handle):
        url = f"https://codeforces.com/api/user.info?handles={handle}"
        response = await self.api_response(url)
        if not response or "firstName" not in response["result"][0]:
            return None
        return response["result"][0]["firstName"]

    async def get_user_info(self, handles):
        url = f"https://codeforces.com/api/user.info"
        response = await self.api_response(url, handles)
        return response['result']

    async def get_users(self, handles, chunk_size=300):
        """Look up many handles at once.

        Returns [True, found, missing]: found maps lower-cased handle -> user info, missing lists
        handles Codeforces does not know. Returns [False, error message] if the API fails.
        """
        url = "https://codeforces.com/api/user.info"
        found, missing = {}, []
        pending = list(dict.fromkeys(h.strip() for h in handles if h.strip()))
        while pending:
            chunk = pending[:chunk_size]
            response = await self.api_response(url, {'handles': ';'.join(chunk)})
            if not response:
                return [False, "Codeforces API Error"]
            if response['status'] == 'OK':
                for user in response['result']:
                    found[user['handle'].lower()] = user
                pending = pending[chunk_size:]
                continue
            # The whole request fails on the first unknown handle; drop it and retry the rest
            match = re.search(r"handle (\S+) not found", response.get('comment', ''))
            if not match:
                return [False, response.get('comment', 'Codeforces API Error')]
            bad = match.group(1).lower()
            missing.extend(h for h in chunk if h.lower() == bad)
            pending = [h for h in pending if h.lower() != bad]
        return [True, found, missing]
