"""Heuristics that point organisers at solves worth a second look. A flag is not proof of anything."""
from constants import (FAST_SOLVE_BASE_MINUTES, FAST_SOLVE_MINUTES_PER_RATING, FAST_SOLVE_FRACTION,
                       FAST_SOLVE_IGNORE_BELOW_PLAYER_RATING)


def expected_minutes(problem_rating):
    return FAST_SOLVE_BASE_MINUTES + max(0, problem_rating - 800) * FAST_SOLVE_MINUTES_PER_RATING


def is_fast_solve(problem_rating, player_rating, minutes):
    """True if the solve took much less time than a problem of this rating usually needs,
    unless the problem is well below the player's own rating."""
    if player_rating and problem_rating < player_rating - FAST_SOLVE_IGNORE_BELOW_PLAYER_RATING:
        return False
    return minutes < FAST_SOLVE_FRACTION * expected_minutes(problem_rating)
