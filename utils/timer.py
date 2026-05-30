import asyncio
import math
import time
import discord


def build_bar(remaining: float, total: int) -> str:
    filled = math.ceil(remaining / total * 10)
    filled = max(0, min(10, filled))
    if remaining <= 5:
        block = "🟥"
    elif remaining <= 10:
        block = "🟨"
    else:
        block = "🟩"
    return block * filled + "⬜" * (10 - filled)


def bar_color(remaining: float) -> discord.Color:
    if remaining <= 5:
        return discord.Color.red()
    elif remaining <= 10:
        return discord.Color.yellow()
    return discord.Color.green()


def turn_header(player_name: str, remaining: float) -> str:
    if remaining <= 3:
        return f"🔴 GO, {player_name}!"
    elif remaining <= 10:
        return f"⚠️ {player_name} — hurry!"
    return f"⏳ {player_name}'s turn!"


def build_embed(player_name: str, remaining: float, total: int) -> discord.Embed:
    header = turn_header(player_name, remaining)
    bar = build_bar(remaining, total)
    secs = int(math.ceil(remaining))
    embed = discord.Embed(
        description=f"{header}\n{bar}\n`{secs}s remaining`",
        color=bar_color(remaining),
    )
    return embed


async def run_timer(
    channel: discord.TextChannel,
    player: discord.Member,
    total_seconds: int,
    on_expire,
) -> tuple[discord.Message, asyncio.Task]:
    expiry = time.monotonic() + total_seconds
    embed = build_embed(player.display_name, total_seconds, total_seconds)
    msg = await channel.send(embed=embed)

    task = asyncio.create_task(
        _timer_loop(msg, player.display_name, total_seconds, expiry, on_expire)
    )
    return msg, task


async def _timer_loop(
    msg: discord.Message,
    player_name: str,
    total_seconds: int,
    expiry: float,
    on_expire,
):
    EDIT_INTERVAL = 1.0

    while True:
        remaining = expiry - time.monotonic()
        if remaining <= 0:
            break

        sleep_for = min(EDIT_INTERVAL, remaining)
        await asyncio.sleep(sleep_for)

        remaining = expiry - time.monotonic()
        if remaining <= 0:
            break

        embed = build_embed(player_name, remaining, total_seconds)
        try:
            await msg.edit(embed=embed)
        except discord.NotFound:
            return  # already deleted by valid submission
        except discord.HTTPException:
            pass

    try:
        await msg.delete()
    except discord.HTTPException:
        pass
    try:
        await on_expire()
    except Exception as e:
        print(f"[timer] on_expire raised an unhandled exception: {e!r}")
