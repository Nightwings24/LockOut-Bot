# ⚔️ Codeforces Lockout Bot

A modern, high-performance Discord bot built for Competitive Programming communities to compete against each other in Codeforces Lockout matches. 

This repository is a fully modernized, **Slash-Command exclusively** rewrite of the classic Lockout-Bot, upgraded to use `discord.py 2.0+` and optimized for seamless server integration.

## ✨ Features

* **Modern UI:** 100% powered by Discord Slash Commands (`/`) and interactive UI components (Modals, Buttons, Menus).
* **1v1 Lockout Matches:** Challenge opponents to timed coding battles with custom rating ranges.
* **Group Rounds:** Host multi-player practice rounds with customizable problem sets.
* **Tournament Integration:** Fully automated Single Elimination, Double Elimination, and Swiss tournaments synced directly with the [Challonge API](https://challonge.com/).
* **Global Elo System:** Climb the server leaderboard. Every match and tournament round updates your server-specific Elo rating.
* **Rating Graphs:** Generate beautiful `matplotlib` graphs tracking your lockout performance over time.
* **Robust Backend:** Powered by Python and PostgreSQL for fast, reliable data management.

## 🚀 Commands Overview

The bot is neatly organized into specific command groups. Type `/` in your server to explore them natively:

* `/handle` - Verify and register your Codeforces handle.
* `/match` - Challenge users to 1v1 matches, view ongoing problems, and check the server ranklist.
* `/round` - Start multi-player group rounds with advanced parameters (points, custom problems, alt accounts).
* `/tournament` - Create, register for, and manage fully automated coding tournaments.
* `/botinfo` - View technical stats, server ping, and uptime.

## 🛠️ Self-Hosting & Setup

To run this bot on your own machine or server, you will need:
* **Python 3.10+**
* **PostgreSQL** (Running locally or hosted)
* A Discord Bot Token (with `applications.commands` scope enabled)
* A Challonge API Key (for tournament features)

### 1. Clone the repository
```bash
git clone [https://github.com/iMayankGaurav/LockOut-Bot.git](https://github.com/iMayankGaurav/LockOut-Bot.git)
cd LockOut-Bot
```

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Environment Variables
Create a ```.env``` file in the root directory and populate it with your credentials:
```
    LOCKOUT_BOT_TOKEN=""
    LOGGING_CHANNEL=""
    DB_NAME=""
    DB_USERNAME=""
    DB_PASSWORD=""
    CHALLONGE_KEY=""
```

### 4. Run the bot
```bash
python main.py
```