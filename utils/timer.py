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


def turn_header(player_name: str, remaining: float) -> str:
    if remaining <= 3:
        return f"🔴 GO, {player_name}!"
    elif remaining <= 10:
        return f"⚠️ {player_name} — hurry!"
    return f"⏳ {player_name}'s turn!"


async def run_timer(
    channel: discord.TextChannel,
    player: discord.Member,
    total_seconds: int,
    on_expire,
) -> tuple[discord.Message, asyncio.Task]:
    expiry = time.monotonic() + total_seconds
    bar = build_bar(total_seconds, total_seconds)
    header = turn_header(player.display_name, total_seconds)
    content = f"{header}\n{bar}\n`{total_seconds}s remaining`"
    msg = await channel.send(content)

    task = asyncio.create_task(
        _timer_loop(msg, player.display_name, total_seconds, expiry, on_expire)
    )
    return msg, task


async def _timer_loop(
    msg: discord.Message,
    player_name: str,
    total_seconds: int,
    expiry: float,          # time.monotonic() value
    on_expire,
):
    EDIT_INTERVAL = 1.0

    while True:
        remaining = expiry - time.monotonic()
        if remaining <= 0:
            break

        # Sleep until the next edit tick or expiry, whichever comes first
        sleep_for = min(EDIT_INTERVAL, remaining)
        await asyncio.sleep(sleep_for)

        remaining = expiry - time.monotonic()
        if remaining <= 0:
            break

        bar = build_bar(remaining, total_seconds)
        header = turn_header(player_name, remaining)
        secs_label = f"{int(math.ceil(remaining))}s remaining"
        try:
            await msg.edit(content=f"{header}\n{bar}\n`{secs_label}`")
        except discord.NotFound:
            return  # already deleted by valid submission
        except discord.HTTPException:
            pass

    # Delete before calling on_expire so the channel is clean first
    try:
        await msg.delete()
    except discord.HTTPException:
        pass
    await on_expire()
