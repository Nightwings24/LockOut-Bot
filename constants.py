import os

AUTO_UPDATE_TIME = 20

SERVER_INVITE = ""
BOT_INVITE = "https://discord.com/oauth2/authorize?client_id=1584494695998820384&permissions=126016&integration_type=0&scope=bot+applications.commands"
GITHUB_LINK = "https://github.com/Nightwings24/LockOut-Bot"

ADMIN_PRIVILEGE_ROLES = ['Admin', 'Moderator', 'Lockout Manager', 'SubCoord', 'Coord']
OWNERS = [802777644256067594]
# Discord user IDs with admin rights in the bot, on top of Manage Server and the roles above
ADMIN_USER_IDS = [
    802777644256067594,   # Nightwings
    758332293869469717,   # anmol0806
    1401201930520367105,  # ishankumar_0812
    1376249668802969693,  # nerfe_d
    1226539980290003026,  # syblus18
]

# Official tournament match format (CP Royale rulebook): 5 problems of increasing
# difficulty worth 100..500 points, 40 minutes, ties broken by time of last score.
DUEL_PROBLEM_COUNT = 5
DUEL_POINTS = [100, 200, 300, 400, 500]
DUEL_RATING_STEP = 100
DUEL_DURATION = 40
DUEL_ACCEPT_TIMEOUT = 60

# Only pick problems from contests held in or after this year (e.g. 2018). Unset or 0: any year.
PROBLEM_MIN_YEAR = int(os.environ.get("PROBLEM_MIN_YEAR") or 0) or None

# Fast-solve alerts: organisers get a private note when a player solves a problem much faster
# than expected. Expected minutes = FAST_SOLVE_BASE_MINUTES + (problem rating - 800) * FAST_SOLVE_MINUTES_PER_RATING.
# A solve is flagged if it took less than FAST_SOLVE_FRACTION of that, and the problem is not
# well below the player's rating. Alerts go to ALERT_CHANNEL (falls back to LOGGING_CHANNEL).
FAST_SOLVE_ALERTS = True
FAST_SOLVE_BASE_MINUTES = 5
FAST_SOLVE_MINUTES_PER_RATING = 0.02
FAST_SOLVE_FRACTION = 0.3
FAST_SOLVE_IGNORE_BELOW_PLAYER_RATING = 200

BACKUP_DIR = "./data/backup/"


