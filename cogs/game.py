import asyncio
import random
import time
import discord
from discord.ext import commands
from discord import app_commands

from models.game_state import GameState
from utils.dictionary import is_real_word
from utils.timer import run_timer
from utils.patterns import PATTERNS, recommend_pattern, get_select_options

# guild_id -> GameState
active_games: dict[int, GameState] = {}

ACTIVE_TURN_ROLE = "Active Turn"


# ─── helpers ────────────────────────────────────────────────────────────────

async def get_or_create_active_turn_role(guild: discord.Guild) -> discord.Role:
    role = discord.utils.get(guild.roles, name=ACTIVE_TURN_ROLE)
    if role is None:
        role = await guild.create_role(name=ACTIVE_TURN_ROLE)
    return role


async def assign_active_turn(guild: discord.Guild, member: discord.Member):
    try:
        role = await get_or_create_active_turn_role(guild)
        await member.add_roles(role)
    except discord.HTTPException:
        pass


async def remove_active_turn(guild: discord.Guild, member: discord.Member):
    try:
        role = discord.utils.get(guild.roles, name=ACTIVE_TURN_ROLE)
        if role and role in member.roles:
            await member.remove_roles(role)
    except discord.HTTPException:
        pass


async def strip_active_turn_from_all(guild: discord.Guild):
    role = discord.utils.get(guild.roles, name=ACTIVE_TURN_ROLE)
    if role is None:
        return
    for member in guild.members:
        if role in member.roles:
            try:
                await member.remove_roles(role)
            except discord.HTTPException:
                pass


async def lock_channel_for_game(channel: discord.TextChannel, guild: discord.Guild):
    """Block @everyone, allow Active Turn role."""
    role = await get_or_create_active_turn_role(guild)
    everyone = guild.default_role
    await channel.set_permissions(everyone, send_messages=False)
    await channel.set_permissions(role, send_messages=True)


async def unlock_channel(channel: discord.TextChannel, guild: discord.Guild):
    """Restore normal messaging after game ends."""
    role = discord.utils.get(guild.roles, name=ACTIVE_TURN_ROLE)
    everyone = guild.default_role
    await channel.set_permissions(everyone, send_messages=None)
    if role:
        await channel.set_permissions(role, overwrite=None)


def build_status_embed(state: GameState, guild: discord.Guild) -> discord.Embed:
    embed = discord.Embed(
        title="🎮  Word Pattern Game",
        color=discord.Color.blurple(),
    )
    mode_label = "Last Standing" if state.mode == "last_standing" else f"Points ({state.round_number}/{state.total_rounds})"
    val_label = state.validation.capitalize()
    embed.add_field(name="Pattern", value=state.pattern_display, inline=False)
    embed.add_field(name="Mode", value=f"{mode_label} | Validation: {val_label}", inline=False)
    embed.add_field(name="Words used", value=str(len(state.used_words)), inline=True)

    order_parts = []
    for mid in state.turn_order:
        member = guild.get_member(mid)
        name = member.display_name if member else str(mid)
        if mid == state.current_player_id:
            order_parts.append(f"**{name}**")
        else:
            order_parts.append(name)
    for mid in state.eliminated:
        member = guild.get_member(mid)
        name = member.display_name if member else str(mid)
        order_parts.append(f"~~{name}~~")

    embed.add_field(name="Turn order", value=" → ".join(order_parts) if order_parts else "—", inline=False)
    return embed


# ─── Setup UI ────────────────────────────────────────────────────────────────

class TimerModal(discord.ui.Modal, title="Set Turn Timer"):
    seconds = discord.ui.TextInput(
        label="Enter seconds (10–120)",
        placeholder="30",
        max_length=3,
    )

    def __init__(self, state: GameState, setup_view: "SetupView"):
        super().__init__()
        self.state = state
        self.setup_view = setup_view

    async def on_submit(self, interaction: discord.Interaction):
        try:
            val = int(self.seconds.value)
            if not 10 <= val <= 120:
                raise ValueError
        except ValueError:
            await interaction.response.send_message(
                "⚠️ Timer must be a number between 10 and 120.", ephemeral=True
            )
            return
        self.state.timer_seconds = val
        await interaction.response.send_message(
            f"⏱ Timer set to **{val}s**.", ephemeral=True
        )
        await self.setup_view.refresh(interaction)


class RoundsModal(discord.ui.Modal, title="Set Number of Rounds"):
    rounds = discord.ui.TextInput(
        label="Enter rounds (1–20)",
        placeholder="5",
        max_length=2,
    )

    def __init__(self, state: GameState, setup_view: "SetupView"):
        super().__init__()
        self.state = state
        self.setup_view = setup_view

    async def on_submit(self, interaction: discord.Interaction):
        try:
            val = int(self.rounds.value)
            if not 1 <= val <= 20:
                raise ValueError
        except ValueError:
            await interaction.response.send_message(
                "⚠️ Rounds must be a number between 1 and 20.", ephemeral=True
            )
            return
        self.state.total_rounds = val
        await interaction.response.send_message(
            f"🔢 Rounds set to **{val}**.", ephemeral=True
        )
        await self.setup_view.refresh(interaction)


class CustomPatternModal(discord.ui.Modal, title="Custom Pattern"):
    pattern = discord.ui.TextInput(
        label="Pattern string (e.g. tion, pre, ology)",
        placeholder="tion",
        max_length=20,
    )
    pattern_type = discord.ui.TextInput(
        label='Type: "endswith" or "startswith"',
        placeholder="endswith",
        max_length=10,
    )

    def __init__(self, state: GameState, setup_view: "SetupView"):
        super().__init__()
        self.state = state
        self.setup_view = setup_view

    async def on_submit(self, interaction: discord.Interaction):
        ptype = self.pattern_type.value.strip().lower()
        if ptype not in ("endswith", "startswith"):
            await interaction.response.send_message(
                '⚠️ Type must be exactly "endswith" or "startswith".', ephemeral=True
            )
            return
        val = self.pattern.value.strip().lower().strip("-")
        prefix = "ends with" if ptype == "endswith" else "starts with"
        self.state.pattern_type = ptype
        self.state.pattern_value = val
        self.state.pattern_display = f"{prefix}: {val}"
        await interaction.response.send_message(
            f"✅ Custom pattern set: **{self.state.pattern_display}**", ephemeral=True
        )
        await self.setup_view.refresh(interaction)


class SetOrderModal(discord.ui.Modal, title="Set Turn Order"):
    order = discord.ui.TextInput(
        label="Mention players in order",
        placeholder="@Clara @Dan @Ben @Alex",
        style=discord.TextStyle.short,
        max_length=500,
    )

    def __init__(self, state: GameState, setup_view: "SetupView", guild: discord.Guild):
        super().__init__()
        self.state = state
        self.setup_view = setup_view
        self.guild = guild

    async def on_submit(self, interaction: discord.Interaction):
        mentions = [m.strip("<@!>") for m in self.order.value.split() if m.startswith("<@")]
        ordered_ids = []
        seen = set()
        for mid_str in mentions:
            try:
                mid = int(mid_str)
            except ValueError:
                continue
            if mid in self.state.turn_order and mid not in seen:
                ordered_ids.append(mid)
                seen.add(mid)

        missing = [mid for mid in self.state.turn_order if mid not in seen]
        ordered_ids.extend(missing)

        self.state.turn_order = ordered_ids
        names = []
        for mid in ordered_ids:
            member = self.guild.get_member(mid)
            names.append(member.display_name if member else str(mid))
        await interaction.response.send_message(
            f"🔀 Order set: {' → '.join(names)}", ephemeral=True
        )
        await self.setup_view.refresh(interaction)


class PatternSelect(discord.ui.Select):
    def __init__(self, state: GameState, setup_view: "SetupView"):
        self.state = state
        self.setup_view = setup_view
        options = [
            discord.SelectOption(label=label, value=idx)
            for label, idx in get_select_options()
        ]
        super().__init__(placeholder="Choose a pattern…", options=options, row=2)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.state.host_id:
            await interaction.response.send_message("Only the host can change settings.", ephemeral=True)
            return
        chosen = PATTERNS[int(self.values[0])]
        if chosen["type"] == "custom":
            await interaction.response.send_modal(CustomPatternModal(self.state, self.setup_view))
            return
        self.state.pattern_type = chosen["type"]
        self.state.pattern_value = chosen["value"]
        self.state.pattern_display = chosen["display"]
        await interaction.response.defer()
        await self.setup_view.refresh(interaction)


class SetupView(discord.ui.View):
    def __init__(self, state: GameState, cog: "GameCog"):
        super().__init__(timeout=300)
        self.state = state
        self.cog = cog
        self.add_item(PatternSelect(state, self))

    def _host_only(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.state.host_id

    async def refresh(self, interaction: discord.Interaction):
        embed = self._build_embed()
        try:
            await interaction.message.edit(embed=embed, view=self)
        except Exception:
            pass

    def _build_embed(self) -> discord.Embed:
        state = self.state

        def sel(key, label):
            return f"**{label}** ✅" if state.mode == key else label

        def val(key, label):
            return f"**{label}** ✅" if state.validation == key else label

        lines = [
            f"Mode: {sel('last_standing', 'Last Standing')}  |  {sel('points', 'Points Mode')}",
            f"Validation: {val('strict', 'Strict')} | {val('generous', 'Generous')} | {val('voting', 'Voting')}",
            f"Pattern: **{state.pattern_display}**",
            f"Timer: **{state.timer_seconds}s**",
        ]
        if state.mode == "points":
            lines.append(f"Rounds: **{state.total_rounds}**")

        joined = [f"<@{p.id}>" for p in state.players]
        lines.append(f"\nPlayers joined ({len(joined)}): {', '.join(joined) if joined else 'none yet'}")

        embed = discord.Embed(
            title=f"🎮  Game Setup — hosted by {state.host_name}",
            description="\n".join(lines),
            color=discord.Color.green(),
        )
        return embed

    # ── Mode buttons ──────────────────────────────────────────────────────────

    @discord.ui.button(label="Last Standing", style=discord.ButtonStyle.primary, row=0)
    async def mode_last(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.state.mode = "last_standing"
        await interaction.response.defer()
        await self.refresh(interaction)

    @discord.ui.button(label="Points Mode", style=discord.ButtonStyle.secondary, row=0)
    async def mode_points(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.state.mode = "points"
        await interaction.response.defer()
        await self.refresh(interaction)

    # ── Validation buttons ────────────────────────────────────────────────────

    @discord.ui.button(label="Strict", style=discord.ButtonStyle.danger, row=1)
    async def val_strict(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.state.validation = "strict"
        await interaction.response.defer()
        await self.refresh(interaction)

    @discord.ui.button(label="Generous", style=discord.ButtonStyle.success, row=1)
    async def val_generous(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.state.validation = "generous"
        await interaction.response.defer()
        await self.refresh(interaction)

    @discord.ui.button(label="Voting", style=discord.ButtonStyle.secondary, row=1)
    async def val_voting(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.state.validation = "voting"
        await interaction.response.defer()
        await self.refresh(interaction)

    # ── Pattern / timer / rounds buttons ─────────────────────────────────────

    @discord.ui.button(label="✨ Recommend pattern", style=discord.ButtonStyle.secondary, row=3)
    async def recommend(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        p = recommend_pattern()
        self.state.pattern_type = p["type"]
        self.state.pattern_value = p["value"]
        self.state.pattern_display = p["display"]
        await interaction.response.send_message(
            f"✨ Suggested: **{p['display']}** (~{p['word_count']} words) — should keep the game going!",
            ephemeral=True,
        )
        await self.refresh(interaction)

    @discord.ui.button(label="⏱ Set timer", style=discord.ButtonStyle.secondary, row=3)
    async def set_timer(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        await interaction.response.send_modal(TimerModal(self.state, self))

    @discord.ui.button(label="🔢 Set rounds", style=discord.ButtonStyle.secondary, row=3)
    async def set_rounds(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        await interaction.response.send_modal(RoundsModal(self.state, self))

    # ── Join / begin / cancel ─────────────────────────────────────────────────

    @discord.ui.button(label="👥 Join Game", style=discord.ButtonStyle.success, row=4)
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if any(p.id == member.id for p in self.state.players):
            return await interaction.response.send_message("You're already in!", ephemeral=True)
        self.state.players.append(member)
        self.state.scores[member.id] = 0
        if len(self.state.players) >= 2 and not any(
            isinstance(c, discord.ui.Button) and c.label == "🔀 Set Order"
            for c in self.children
        ):
            self.add_item(SetOrderButton(self.state, self))
        await interaction.response.defer()
        await self.refresh(interaction)

    @discord.ui.button(label="▶ Begin Game", style=discord.ButtonStyle.primary, row=4)
    async def begin(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        if len(self.state.players) < 2:
            return await interaction.response.send_message(
                "Need at least 2 players to begin.", ephemeral=True
            )
        self.stop()
        await interaction.response.defer()
        await self.cog.begin_game(interaction, self.state)

    @discord.ui.button(label="❌ Cancel", style=discord.ButtonStyle.danger, row=4)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._host_only(interaction):
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.stop()
        active_games.pop(self.state.guild_id, None)
        await interaction.response.send_message("❌ Game cancelled.")
        await interaction.message.delete()


class SetOrderButton(discord.ui.Button):
    def __init__(self, state: GameState, setup_view: SetupView):
        super().__init__(label="🔀 Set Order", style=discord.ButtonStyle.secondary, row=4)
        self.state = state
        self.setup_view = setup_view

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.state.host_id:
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.state.turn_order = [p.id for p in self.state.players]
        await interaction.response.send_modal(
            SetOrderModal(self.state, self.setup_view, interaction.guild)
        )


# ─── Active game panel ────────────────────────────────────────────────────────

class ActiveGameView(discord.ui.View):
    def __init__(self, state: GameState, cog: "GameCog"):
        super().__init__(timeout=None)
        self.state = state
        self.cog = cog

    @discord.ui.button(label="⏭ Skip Player", style=discord.ButtonStyle.secondary)
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.state.host_id:
            return await interaction.response.send_message("Host only.", ephemeral=True)
        await interaction.response.send_message("⏭ Skipping current player…", ephemeral=True)
        await self.cog.advance_to_next_turn(interaction.guild, interaction.channel, self.state, reason="skip")

    @discord.ui.button(label="🛑 Stop Game", style=discord.ButtonStyle.danger)
    async def stop_game(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.state.host_id:
            return await interaction.response.send_message("Host only.", ephemeral=True)
        self.stop()
        await interaction.response.send_message("🛑 Game stopped by host.")
        await self.cog.end_game(interaction.guild, interaction.channel, self.state, winner_id=None)


# ─── Voting UI ────────────────────────────────────────────────────────────────

class VoteView(discord.ui.View):
    def __init__(self, state: GameState, submitter_id: int, word: str, cog: "GameCog",
                 guild: discord.Guild, channel: discord.TextChannel):
        super().__init__(timeout=10)
        self.state = state
        self.submitter_id = submitter_id
        self.word = word
        self.cog = cog
        self.guild = guild
        self.channel = channel
        self.votes: dict[int, bool] = {}  # voter_id -> True/False
        self.result: bool | None = None

    async def _finish(self, interaction: discord.Interaction | None = None):
        self.stop()
        yes = sum(1 for v in self.votes.values() if v)
        no = sum(1 for v in self.votes.values() if not v)
        accepted = yes > no  # tie = rejected
        self.result = accepted
        if interaction:
            await interaction.response.defer()
        msg = f"🗳️ Vote result for **{self.word}**: {'✅ Accepted' if accepted else '❌ Rejected'} ({yes}✅ / {no}❌)"
        await self.channel.send(msg)
        if accepted:
            await self.cog._accept_word(self.guild, self.channel, self.state, self.word)
        else:
            member = self.guild.get_member(self.submitter_id)
            if self.state.mode == "last_standing":
                await self.channel.send(f"💀 {member.mention if member else 'Player'} is eliminated.")
                self.state.eliminate_player(self.submitter_id)
                if member:
                    await remove_active_turn(self.guild, member)
                await self.cog._check_game_over(self.guild, self.channel, self.state)
            else:
                await self.cog.advance_to_next_turn(self.guild, self.channel, self.state)

    @discord.ui.button(label="✅ Accept", style=discord.ButtonStyle.success)
    async def vote_yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id == self.submitter_id:
            return await interaction.response.send_message("You can't vote on your own word.", ephemeral=True)
        self.votes[interaction.user.id] = True
        await interaction.response.send_message("Voted ✅", ephemeral=True)
        eligible = [mid for mid in self.state.turn_order if mid != self.submitter_id]
        if len(self.votes) >= len(eligible):
            await self._finish()

    @discord.ui.button(label="❌ Reject", style=discord.ButtonStyle.danger)
    async def vote_no(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id == self.submitter_id:
            return await interaction.response.send_message("You can't vote on your own word.", ephemeral=True)
        self.votes[interaction.user.id] = False
        await interaction.response.send_message("Voted ❌", ephemeral=True)
        eligible = [mid for mid in self.state.turn_order if mid != self.submitter_id]
        if len(self.votes) >= len(eligible):
            await self._finish()

    async def on_timeout(self):
        await self._finish()


# ─── Flavor messages ─────────────────────────────────────────────────────────

def _flavor_message(name: str, remaining: float, total: int) -> str:
    pct = remaining / total if total > 0 else 0

    if remaining <= 5:
        msgs = [
            f"that was a close one, {name}! 😅",
            f"barely made it, {name}! 😰",
            f"cutting it REAL close, {name}! 💀",
            f"with seconds to spare, {name}! 😤",
        ]
    elif pct < 0.30:
        msgs = [
            f"squeezed that one in, {name}! ⏰",
            f"phew! good one, {name}! 😬",
            f"just in time, {name}! 👀",
            f"close call, {name}! 😅",
        ]
    elif pct < 0.65:
        msgs = [
            f"nice one, {name}!",
            f"good word, {name}! 👍",
            f"well played, {name}!",
            f"solid, {name}! 🙂",
        ]
    elif pct < 0.85:
        msgs = [
            f"quick thinking, {name}! ⚡",
            f"speedy, {name}! 🏃",
            f"on the ball, {name}! 🎯",
            f"nice and fast, {name}!",
        ]
    else:
        msgs = [
            f"lightning fast, {name}! ⚡⚡",
            f"instant, {name}! 🚀",
            f"didn't even think twice, {name}! 😎",
            f"blink and you'd miss it, {name}! ⚡",
        ]
    return random.choice(msgs)


# ─── GameCog ─────────────────────────────────────────────────────────────────

class GameCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # timer_tasks: guild_id -> asyncio.Task
        self.timer_tasks: dict[int, asyncio.Task] = {}
        # timer_messages: guild_id -> discord.Message
        self.timer_messages: dict[int, discord.Message] = {}
        # status_messages: guild_id -> discord.Message
        self.status_messages: dict[int, discord.Message] = {}
        # pending_vote: guild_id -> bool (a vote is running, block new submissions)
        self.pending_vote: dict[int, bool] = {}

    # ── Commands ──────────────────────────────────────────────────────────────

    @commands.command(name="start")
    async def start(self, ctx: commands.Context):
        guild_id = ctx.guild.id
        if guild_id in active_games:
            return await ctx.send("⚠️ A game is already running! Use `!scores` to check status.")

        state = GameState(
            host_id=ctx.author.id,
            host_name=ctx.author.display_name,
            channel_id=ctx.channel.id,
            guild_id=guild_id,
        )
        active_games[guild_id] = state
        view = SetupView(state, self)
        embed = view._build_embed()
        msg = await ctx.send(embed=embed, view=view)
        state.setup_message_id = msg.id

    @commands.command(name="scores")
    async def scores(self, ctx: commands.Context):
        state = active_games.get(ctx.guild.id)
        if not state:
            return await ctx.send("No active game.")
        lines = []
        for mid, score in sorted(state.scores.items(), key=lambda x: -x[1]):
            member = ctx.guild.get_member(mid)
            name = member.display_name if member else str(mid)
            elim = " 💀" if mid in state.eliminated else ""
            lines.append(f"{name}: {score} pts{elim}")
        await ctx.send("**Scores:**\n" + ("\n".join(lines) or "No scores yet."))

    @commands.command(name="wordlist")
    async def wordlist(self, ctx: commands.Context):
        state = active_games.get(ctx.guild.id)
        if not state:
            return await ctx.send("No active game.")
        words = ", ".join(state.words_this_game) if state.words_this_game else "none yet"
        try:
            await ctx.author.send(f"📋 Words used this game:\n{words}")
            await ctx.send("📬 Sent you a DM!", delete_after=5)
        except discord.Forbidden:
            await ctx.send(f"📋 Words used: {words}")

    @commands.command(name="help")
    async def help_cmd(self, ctx: commands.Context):
        embed = discord.Embed(title="🎮 Word Pattern Game — Help", color=discord.Color.blurple())
        embed.add_field(name="Commands", value=(
            "`!start` — Open game setup panel\n"
            "`!scores` — Show current scores\n"
            "`!wordlist` — DM you the used word list\n"
            "`!help` — This message"
        ), inline=False)
        embed.add_field(name="How to play", value=(
            "During your turn, type a word matching the pattern.\n"
            "Words must be real English words and not already used.\n"
            "Only the current player can type in the game channel."
        ), inline=False)
        await ctx.send(embed=embed)

    # ── Game start ────────────────────────────────────────────────────────────

    async def begin_game(self, interaction: discord.Interaction, state: GameState):
        guild = interaction.guild
        channel = interaction.channel

        random.shuffle(state.players)
        state.turn_order = [p.id for p in state.players]
        state.player_names = {p.id: p.display_name for p in state.players}
        state.current_index = 0
        state.active = True

        await strip_active_turn_from_all(guild)
        await lock_channel_for_game(channel, guild)

        order_names = []
        for mid in state.turn_order:
            m = guild.get_member(mid)
            order_names.append(m.display_name if m else str(mid))
        await channel.send(f"🔀 Turn order: {' → '.join(order_names)}")

        embed = build_status_embed(state, guild)
        view = ActiveGameView(state, self)
        status_msg = await channel.send(embed=embed, view=view)
        state.status_message_id = status_msg.id
        self.status_messages[guild.id] = status_msg

        await self._start_turn(guild, channel, state)

    async def _start_turn(self, guild: discord.Guild, channel: discord.TextChannel, state: GameState):
        current_id = state.current_player_id
        member = guild.get_member(current_id)
        if member is None:
            state.eliminate_player(current_id)
            await self._check_game_over(guild, channel, state)
            return

        await assign_active_turn(guild, member)
        await self._update_status(guild, state)
        state.turn_id += 1
        state.accepting_input = True
        state.turn_start_time = time.monotonic()

        async def on_expire():
            state.accepting_input = False  # block submissions immediately, before any awaits
            await self._handle_timeout(guild, channel, state, current_id)

        msg, task = await run_timer(channel, member, state.timer_seconds, on_expire)
        self.timer_messages[guild.id] = msg
        self.timer_tasks[guild.id] = task

    async def _update_status(self, guild: discord.Guild, state: GameState):
        msg = self.status_messages.get(guild.id)
        if msg:
            embed = build_status_embed(state, guild)
            try:
                await msg.edit(embed=embed)
            except discord.HTTPException:
                pass

    # ── Word submission listener ───────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        if not message.guild:
            return
        state = active_games.get(message.guild.id)
        if not state or not state.active:
            return
        if message.channel.id != state.channel_id:
            return
        if message.content.startswith("!"):
            return
        if message.author.id != state.current_player_id:
            return

        # Capture turn_id before any await so timer-fired turn advances don't corrupt it
        turn_id = state.turn_id

        # Delete the message regardless of timer state — cleans up buzzer-beater messages
        try:
            await message.delete()
        except discord.HTTPException:
            pass

        # These checks happen after delete so the message is always cleaned up first
        if not state.accepting_input:
            return
        if self.pending_vote.get(message.guild.id):
            return

        word = message.content.strip().split()[0]
        await self._process_submission(message.guild, message.channel, state, message.author, word, turn_id)

    async def _process_submission(
        self,
        guild: discord.Guild,
        channel: discord.TextChannel,
        state: GameState,
        member: discord.Member,
        word: str,
        turn_id: int,
    ):
        word_lower = word.lower()

        # 1. Pattern check (no await — safe)
        if not state.matches_pattern(word_lower):
            if state.turn_id != turn_id:
                return
            await self._handle_invalid(guild, channel, state, member, word,
                                       f"**{word}** doesn't match the pattern ({state.pattern_display}).")
            return

        # 2. Already used check (no await — safe)
        if word_lower in state.used_words:
            if state.turn_id != turn_id:
                return
            await self._handle_invalid(guild, channel, state, member, word,
                                       f"**{word}** has already been used!")
            return

        # 3. Dictionary check — await, so verify state hasn't changed after
        valid, reason = await is_real_word(word_lower)
        if state.turn_id != turn_id or not state.active:
            return  # timer expired (turn advanced or game ended) while API was in flight
        if not valid:
            await self._handle_invalid(guild, channel, state, member, word,
                                       f"**{word}** — {reason}.")
            return

        if state.validation == "voting":
            await self._start_vote(guild, channel, state, member.id, word)
        else:
            await self._accept_word(guild, channel, state, word)

    async def _handle_invalid(
        self, guild, channel, state: GameState, member: discord.Member, word: str, reason: str
    ):
        if state.validation == "strict":
            await self._cancel_timer(guild)
            await channel.send(f"❌ {reason}")
            if state.mode == "last_standing":
                await channel.send(f"💀 {member.mention} is eliminated!")
                state.eliminate_player(member.id)
                await remove_active_turn(guild, member)
                await self._check_game_over(guild, channel, state)
            else:
                await remove_active_turn(guild, member)
                await self.advance_to_next_turn(guild, channel, state)
        elif state.validation == "generous":
            await channel.send(f"⚠️ {reason} Try again!")
        elif state.validation == "voting":
            # in voting mode, pattern/dupe failures are immediate rejections
            await self._cancel_timer(guild)
            await channel.send(f"❌ {reason}")
            if state.mode == "last_standing":
                await channel.send(f"💀 {member.mention} is eliminated!")
                state.eliminate_player(member.id)
                await remove_active_turn(guild, member)
                await self._check_game_over(guild, channel, state)
            else:
                await remove_active_turn(guild, member)
                await self.advance_to_next_turn(guild, channel, state)

    async def _accept_word(self, guild: discord.Guild, channel: discord.TextChannel, state: GameState, word: str):
        state.accepting_input = False  # block any further messages this turn
        elapsed = time.monotonic() - state.turn_start_time
        remaining = max(0.0, state.timer_seconds - elapsed)
        await self._cancel_timer(guild)
        state.used_words.add(word.lower())
        state.words_this_game.append(word.lower())
        submitter_id = state.current_player_id
        state.scores[submitter_id] = state.scores.get(submitter_id, 0) + 1

        member = guild.get_member(submitter_id)
        name = member.display_name if member else "Player"
        flavor = _flavor_message(name, remaining, state.timer_seconds)
        count = len(state.used_words)
        await channel.send(f"✅ **{word}** — {flavor} ({'1 word' if count == 1 else f'{count} words'})")

        await remove_active_turn(guild, member)
        await self.advance_to_next_turn(guild, channel, state)

    async def _start_vote(
        self, guild: discord.Guild, channel: discord.TextChannel,
        state: GameState, submitter_id: int, word: str
    ):
        await self._cancel_timer(guild)
        self.pending_vote[guild.id] = True
        view = VoteView(state, submitter_id, word, self, guild, channel)
        await channel.send(
            f"🗳️ Vote: is **{word}** a valid word? (10 seconds)", view=view
        )
        await asyncio.sleep(10)
        if not view.is_finished():
            await view._finish()
        self.pending_vote[guild.id] = False

    async def _handle_timeout(
        self, guild: discord.Guild, channel: discord.TextChannel,
        state: GameState, timed_out_id: int
    ):
        if not state.active:
            return
        if state.current_player_id != timed_out_id:
            return

        member = guild.get_member(timed_out_id)
        name = member.mention if member else "Player"

        if state.mode == "last_standing":
            await channel.send(f"⏰ Time's up, {name}! 💀 Eliminated.")
            state.eliminate_player(timed_out_id)
            if member:
                await remove_active_turn(guild, member)
            await self._check_game_over(guild, channel, state)
        else:
            await channel.send(f"⏰ Time's up, {name}! No point this round.")
            if member:
                await remove_active_turn(guild, member)
            await self.advance_to_next_turn(guild, channel, state)

    async def advance_to_next_turn(
        self, guild: discord.Guild, channel: discord.TextChannel,
        state: GameState, reason: str = ""
    ):
        if not state.active:
            return

        if reason == "skip":
            current_id = state.current_player_id
            member = guild.get_member(current_id)
            if member:
                await remove_active_turn(guild, member)
            await self._cancel_timer(guild)

        state.advance_turn()

        # Points mode: check if a full round completed
        if state.mode == "points":
            if state.current_index == 0:
                state.round_number += 1
                if state.round_number > state.total_rounds:
                    await self.end_game(guild, channel, state, winner_id=None)
                    return

        if not state.turn_order:
            await self.end_game(guild, channel, state, winner_id=None)
            return

        await self._start_turn(guild, channel, state)

    async def _check_game_over(
        self, guild: discord.Guild, channel: discord.TextChannel, state: GameState
    ):
        if state.mode == "last_standing":
            if len(state.turn_order) <= 1:
                winner_id = state.turn_order[0] if state.turn_order else None
                await self.end_game(guild, channel, state, winner_id=winner_id)
            else:
                await self.advance_to_next_turn(guild, channel, state)
        else:
            await self.advance_to_next_turn(guild, channel, state)

    async def end_game(
        self, guild: discord.Guild, channel: discord.TextChannel,
        state: GameState, winner_id: int | None = None
    ):
        state.active = False
        active_games.pop(guild.id, None)
        await self._cancel_timer(guild)

        # Cleanup — wrapped so failures never suppress the end message
        try:
            await strip_active_turn_from_all(guild)
        except Exception:
            pass
        try:
            await unlock_channel(channel, guild)
        except Exception:
            pass

        # Build end message using stored names — never depends on get_member cache
        if winner_id is not None:
            winner_name = state.player_names.get(winner_id, "Unknown player")
            await channel.send(
                f"🏆 **{winner_name}** wins! Last one standing!\n"
                f"📋 {len(state.used_words)} words used. Type `!start` to play again!"
            )
        elif state.mode == "points":
            top_score = max(state.scores.values(), default=0)
            names = " & ".join(
                state.player_names.get(mid, str(mid))
                for mid, s in state.scores.items()
                if s == top_score
            ) or "Nobody"
            await channel.send(
                f"🏆 Game over! **{names}** wins with **{top_score} points**!\n"
                f"📋 {len(state.used_words)} words used. Type `!start` to play again!"
            )
        else:
            await channel.send("🛑 Game ended. Type `!start` to play again!")

    async def _cancel_timer(self, guild_id: int | discord.Guild):
        gid = guild_id if isinstance(guild_id, int) else guild_id.id
        task = self.timer_tasks.pop(gid, None)
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()
        msg = self.timer_messages.pop(gid, None)
        if msg:
            try:
                await msg.delete()
            except discord.HTTPException:
                pass


async def setup(bot: commands.Bot):
    await bot.add_cog(GameCog(bot))
