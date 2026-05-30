from dataclasses import dataclass, field
from typing import Optional


@dataclass
class GameState:
    host_id: int
    host_name: str
    channel_id: int
    guild_id: int

    # Setup choices
    mode: str = "last_standing"       # "last_standing" | "points"
    validation: str = "generous"      # "strict" | "generous" | "voting"
    pattern_type: str = "endswith"    # "endswith" | "startswith"
    pattern_value: str = "ation"
    pattern_display: str = "ends with: -ation"
    timer_seconds: int = 30
    total_rounds: int = 5             # points mode only

    # Lobby
    players: list = field(default_factory=list)        # list of discord.Member
    turn_order: list = field(default_factory=list)     # ordered list of member ids
    player_names: dict = field(default_factory=dict)   # member_id -> display_name, set at game start

    # Runtime
    active: bool = False
    accepting_input: bool = False    # False between turns and after timer fires
    turn_id: int = 0                 # incremented each turn; stale submissions check this
    turn_start_time: float = 0.0     # time.monotonic() at start of current turn
    current_index: int = 0           # index into turn_order
    used_words: set = field(default_factory=set)
    scores: dict = field(default_factory=dict)    # member_id -> int
    eliminated: set = field(default_factory=set)  # member ids
    round_number: int = 1
    words_this_game: list = field(default_factory=list)  # ordered submission log

    # Discord message references (set at runtime)
    status_message_id: Optional[int] = None
    timer_message_id: Optional[int] = None
    setup_message_id: Optional[int] = None

    @property
    def current_player_id(self) -> Optional[int]:
        if not self.turn_order:
            return None
        return self.turn_order[self.current_index]

    def advance_turn(self):
        if not self.turn_order:
            return
        self.current_index = (self.current_index + 1) % len(self.turn_order)

    def eliminate_player(self, member_id: int):
        self.eliminated.add(member_id)
        if member_id in self.turn_order:
            idx = self.turn_order.index(member_id)
            self.turn_order.remove(member_id)
            if self.current_index >= len(self.turn_order):
                self.current_index = 0
            elif idx < self.current_index:
                self.current_index -= 1

    def matches_pattern(self, word: str) -> bool:
        w = word.lower()
        v = self.pattern_value.lower()
        if self.pattern_type == "endswith":
            return w.endswith(v)
        return w.startswith(v)
