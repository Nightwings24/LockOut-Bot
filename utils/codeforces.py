import json
import random
import math

from utils import cf_api
from data import dbconn

db = dbconn.DbConn()
cf = cf_api.CodeforcesAPI()

authors = None


def isNonStandard(contest_name):
    names = [
        'wild', 'fools', 'unrated', 'surprise', 'unknown', 'friday', 'q#', 'testing',
        'marathon', 'kotlin', 'onsite', 'experimental', 'abbyy']
    for x in names:
        if x in contest_name.lower():
            return True
    return False


def isAuthor(handles, problem):
    setters = authors.get(str(problem.id))
    if not setters:
        return False
    setters = {h.lower() for h in setters}
    return any(handle.lower() in setters for handle in handles)


def filter_problems(all_problems, user_problems, handles):
    global authors
    # Optional hand-written list of contest setters (see README); without it nobody is filtered as a setter
    try:
        with open('./data/authors.json') as f:
            authors = json.load(f)
    except (OSError, ValueError):
        authors = {}
    contest_names = db.get_contest_names()
    unsolved = []
    names = [x.name for x in user_problems]
    names.sort()

    for problem in all_problems:
        if isNonStandard(contest_names.get(problem.id, "")) or isAuthor(handles, problem):
            continue

        found = False
        l, r = 0, len(names) - 1
        while l <= r:
            mid = int((l+r)/2)
            if names[mid] > problem.name:
                r = mid - 1
            elif names[mid] < problem.name:
                l = mid + 1
            else:
                found = True
                break

        if not found:
            unsolved.append(problem)

    return unsolved


async def find_problems(handles, ratings, exclude_names=()):
    all_problems = db.get_problems()
    user_problems = []
    for handle in handles:
        resp = await cf.get_user_problems(handle)
        if not resp[0]:
            return resp
        user_problems.extend(resp[1])

    user_problems = list(set(user_problems))

    unsolved_problems = filter_problems(all_problems, user_problems, handles)
    if exclude_names:
        unsolved_problems = [p for p in unsolved_problems if p.name not in set(exclude_names)]

    selected = []
    for x in ratings:
        problem = None
        options = [p for p in unsolved_problems if p.rating == x and p not in selected]
        weights = [int(p.id * math.sqrt(p.id)) for p in options]
        if options:
            problem = random.choices(options, weights, k=1)[0]
        if not problem:
            return [False, f"Not enough problems with rating {x} left!"]
        selected.append(problem)

    return [True, selected]


def get_solve_time(sub, id, index):
    best = 1e18
    for x in sub:
        if x.id == int(id) and x.index == index:
            if x.verdict == 'OK':
                best = min(best, x.sub_time)
            if x.verdict is None or x.verdict == 'TESTING':
                return -1
    return best
