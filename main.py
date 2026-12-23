import discord
import os
import datetime

from dotenv import load_dotenv

# Load .env before importing modules that read environment variables
load_dotenv()

from discord.ext.commands import Bot, when_mentioned_or
from discord import app_commands  # NEW: Required for slash command error handling
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from discord.ext.commands import CommandNotFound, CommandOnCooldown, MissingPermissions, MissingRequiredArgument, BadArgument, MemberNotFound

from utils import tasks, cf_api, web
from constants import AUTO_UPDATE_TIME

intents = discord.Intents.default()
intents.message_content = True
intents.members = False
client = Bot(case_insensitive=True, description="Lockout Bot", command_prefix=when_mentioned_or("."), intents=intents)

logging_channel = None
scheduler = None


@client.event
async def on_ready():
    await client.change_presence(activity=discord.Game(name="in matches ⚔️"))
    global logging_channel, scheduler
    logging_channel = await client.fetch_channel(os.environ.get("LOGGING_CHANNEL"))
    await logging_channel.send(f"Bot ready")

    # on_ready fires again after every reconnect; set the scheduler up only once
    if scheduler is not None:
        return

    scheduler = AsyncIOScheduler()
    scheduler.add_job(update, 'interval', seconds=AUTO_UPDATE_TIME, max_instances=1, coalesce=True)
    scheduler.add_job(tasks.create_backup, CronTrigger(hour="0, 6, 12, 18", timezone="Asia/Kolkata"), [client])
    scheduler.add_job(tasks.update_ratings, CronTrigger(minute="30", timezone="Asia/Kolkata"), [client])
    scheduler.add_job(tasks.update_problemset, CronTrigger(hour="8", timezone="Asia/Kolkata"), [client])
    scheduler.add_job(tasks.refresh_bracket, 'interval', minutes=2, max_instances=1, coalesce=True)
    scheduler.start()

    global web_runner
    try:
        web_runner = await web.start()
    except OSError as e:
        print(f"Could not start the live page: {e}")

    # A fresh database has no problems, so no match can start until the daily job runs
    # Also run it if contests are missing their start times (databases created before that column)
    if tasks.db.get_count("problems") == 0 or tasks.db.count_contests_without_start_time() > 0:
        await tasks.update_problemset(client)


async def update():
    await tasks.recover_from_cf_outage(client)
    await tasks.update_matches(client)
    await tasks.update_rounds(client)
    await tasks.check_cf_outage(client)


# -----------------------------------------------------------
# OLD ERROR HANDLER (Keeps legacy '.' prefix commands working)
# -----------------------------------------------------------
@client.event
async def on_command_error(ctx: discord.ext.commands.Context, error: Exception):
    if isinstance(error, CommandNotFound):
        pass

    elif isinstance(error, CommandOnCooldown):
        tot = error.cooldown.per
        rem = error.retry_after
        msg = f"{ctx.author.mention} That command has a default cooldown of {str(datetime.timedelta(seconds=tot)).split('.')[0]}.\n"
        msg += f"Please retry after {str(datetime.timedelta(seconds=rem)).split('.')[0]}."
        embed = discord.Embed(description=msg, color=discord.Color.red())
        embed.set_author(name=f"Slow down!")
        await ctx.send(embed=embed)

    elif isinstance(error, MemberNotFound):
        command = ctx.command
        command.reset_cooldown(ctx)
        await ctx.send(embed=discord.Embed(description=f"`{str(error)}`\nTry mentioning the user instead of typing name/id", color=discord.Color.gold()))

    elif isinstance(error, BadArgument) or isinstance(error, MissingRequiredArgument):
        command = ctx.command
        command.reset_cooldown(ctx)
        usage = f"`.{str(command)} "
        params = []
        for key, value in command.params.items():
            if key not in ['self', 'ctx']:
                params.append(f"[{key}]" if "NoneType" in str(value) else f"<{key}>")
        usage += ' '.join(params)
        usage += '`'
        if command.help:
            usage += f"\n\n{command.help}"
        await ctx.send(embed=discord.Embed(description=f"The correct usage is: {usage}", color=discord.Color.gold()))

    elif isinstance(error, MissingPermissions):
        await ctx.send(f"{str(error)}")

    else:
        desc = f"{ctx.author.name}({ctx.author.id}) {ctx.guild.name}({ctx.guild.id}) {ctx.message.content}\n"
        desc += f"**{str(error)}**"
        if logging_channel:
            await logging_channel.send(desc)


# -----------------------------------------------------------
# NEW ERROR HANDLER (For modern '/' slash commands)
# -----------------------------------------------------------
@client.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CommandOnCooldown):
        await interaction.response.send_message(f"Slow down! Try again in {error.retry_after:.2f}s", ephemeral=True)
    elif isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("You don't have permission to do this.", ephemeral=True)
    else:
        # Logs unexpected slash command errors to your logging channel
        if logging_channel:
            await logging_channel.send(f"Slash Command Error from {interaction.user}: {error}")
        
        # Ephemeral means only the user who typed the command can see this error message
        if not interaction.response.is_done():
            await interaction.response.send_message(f"An error occurred: {error}", ephemeral=True)


# -----------------------------------------------------------
# BOT BOOTUP SEQUENCE
# -----------------------------------------------------------
async def setup_hook():
    # 1. Load all the cogs
    for filename in os.listdir('./cogs'):
        if filename.endswith('.py'):
            try:
                await client.load_extension(f'cogs.{filename[:-3]}')
                print(f'Loaded {filename}')
            except Exception as e:
                print(f'Failed to load file {filename}: {str(e)}')
    
    # 2. THE MAGIC SYNC (Tells Discord about your new slash commands)
    try:
        synced = await client.tree.sync()
        print(f"Synced {len(synced)} slash commands globally to Discord!")
    except Exception as e:
        print(f"Failed to sync slash commands: {e}")

client.setup_hook = setup_hook

_discord_close = client.close


web_runner = None


async def close():
    if web_runner is not None:
        await web_runner.cleanup()
    await cf_api.close_session()
    await _discord_close()

client.close = close

if __name__ == "__main__":
    token = os.environ.get('LOCKOUT_BOT_TOKEN')
    client.run(token)