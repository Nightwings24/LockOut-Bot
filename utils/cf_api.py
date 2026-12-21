import aiohttp
import asyncio
import re

from collections import namedtuple


class CodeforcesAPI:
    def __init__(self):
        pass

    async def api_response(self, url, params=None):
        try:
            tries = 0
            async with aiohttp.ClientSession() as session:
                while tries < 5:
                    tries += 1
                    async with session.get(url, params=params) as resp:
                        response = {}
                        if resp.status == 503:
                            response['status'] = "FAILED"
                            response['comment'] = "limit exceeded"
                        else:
                            response = await resp.json()

                        if response['status'] == 'FAILED' and 'limit exceeded' in response['comment'].lower():
                            await asyncio.sleep(1)
                        else:
                            return response
                return response
        except Exception as e:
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
            data = []
            Problem = namedtuple('Problem', 'id index name type rating sub_time verdict sub_id')
            for x in response['result']:
                y = x['problem']
                # Keep submissions to unrated problems too (gym, unrated copies of a problem): a player
                # who tried a problem anywhere must not get it again under another contest ID
                data.append(Problem(y.get('contestId'), y['index'], y['name'], y.get('type'), y.get('rating'),
                                    x['creationTimeSeconds'], x.get('verdict'), x.get('id')))
            return [True, data]
        except Exception as e:
            return [False, str(e)]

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
