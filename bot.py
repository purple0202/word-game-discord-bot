import asyncio
import os
import discord
from discord.ext import commands
from dotenv import load_dotenv

from cogs.game import strip_active_turn_from_all

load_dotenv()

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} ({bot.user.id})")
    # Clean up any stuck Active Turn roles from a previous crash
    for guild in bot.guilds:
        try:
            await strip_active_turn_from_all(guild)
        except Exception as e:
            print(f"Cleanup error in {guild.name}: {e}")
    print("Ready.")


async def main():
    async with bot:
        await bot.load_extension("cogs.game")
        await bot.load_extension("cogs.admin")
        token = os.getenv("BOT_TOKEN")
        if not token:
            raise RuntimeError("BOT_TOKEN not set in .env")
        await bot.start(token)


if __name__ == "__main__":
    asyncio.run(main())
