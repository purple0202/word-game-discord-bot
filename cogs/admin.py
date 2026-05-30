"""
Admin cog — host-only text commands that mirror the panel buttons,
useful if the setup message scrolls out of view.
"""
import discord
from discord.ext import commands

from cogs.game import active_games, GameCog


class AdminCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _get_game_cog(self) -> GameCog | None:
        return self.bot.get_cog("GameCog")

    @commands.command(name="skip")
    async def skip(self, ctx: commands.Context):
        state = active_games.get(ctx.guild.id)
        if not state or not state.active:
            return await ctx.send("No active game.")
        if ctx.author.id != state.host_id:
            return await ctx.send("Only the host can skip players.")
        cog = self._get_game_cog()
        if cog:
            await ctx.send("⏭ Skipping current player…")
            await cog.advance_to_next_turn(ctx.guild, ctx.channel, state, reason="skip")

    @commands.command(name="stop")
    async def stop(self, ctx: commands.Context):
        state = active_games.get(ctx.guild.id)
        if not state or not state.active:
            return await ctx.send("No active game.")
        if ctx.author.id != state.host_id:
            return await ctx.send("Only the host can stop the game.")
        cog = self._get_game_cog()
        if cog:
            await ctx.send("🛑 Game stopped by host.")
            await cog.end_game(ctx.guild, ctx.channel, state, winner_id=None)

    @commands.command(name="setorder")
    async def setorder(self, ctx: commands.Context, *mentions: discord.Member):
        state = active_games.get(ctx.guild.id)
        if not state:
            return await ctx.send("No active game.")
        if ctx.author.id != state.host_id:
            return await ctx.send("Only the host can set the order.")
        if not mentions:
            return await ctx.send("Usage: `!setorder @Player1 @Player2 …`")

        requested_ids = [m.id for m in mentions]
        new_order = [mid for mid in requested_ids if mid in state.turn_order]
        missing = [mid for mid in state.turn_order if mid not in new_order]
        new_order.extend(missing)
        state.turn_order = new_order
        state.current_index = 0

        names = []
        for mid in new_order:
            member = ctx.guild.get_member(mid)
            names.append(member.display_name if member else str(mid))
        await ctx.send(f"🔀 New order: {' → '.join(names)}")


async def setup(bot: commands.Bot):
    await bot.add_cog(AdminCog(bot))
