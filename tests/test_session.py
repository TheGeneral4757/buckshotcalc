"""Tests for buckshotcalc.tui.session (SPEC.md §9, M7 acceptance)."""

from __future__ import annotations

import pytest

from buckshotcalc.engine.rules import default_rules
from buckshotcalc.engine.state import (
    ChamberState,
    GameMode,
    GameState,
    Item,
    ItemCounts,
    Player,
    Shell,
)
from buckshotcalc.tui.session import (
    InvariantViolation,
    NoMatchingOutcomeError,
    NoUndoHistoryError,
    Session,
    SessionError,
)

RULES = default_rules()


def _state(
    live: int,
    blank: int,
    hp: tuple[int, int] = (4, 4),
    max_hp: int = 4,
    turn: Player = Player.PLAYER,
    items: tuple[ItemCounts, ItemCounts] | None = None,
    sawed: bool = False,
    cuffed: tuple[bool, bool] = (False, False),
    dealer_knows: frozenset[int] = frozenset(),
) -> GameState:
    chamber = ChamberState.create(tuple([None] * (live + blank)), live, blank)
    return GameState.create(
        chamber=chamber,
        hp=hp,
        max_hp=max_hp,
        turn=turn,
        items=items,
        sawed=sawed,
        cuffed=cuffed,
        dealer_knows=dealer_knows,
    )


def _session(state: GameState) -> Session:
    return Session(RULES, GameMode.BASE, state)


# ---------------------------------------------------------------------------
# Undo
# ---------------------------------------------------------------------------


def test_undo_restores_exact_prior_state_across_mixed_sequence():
    """A long, mixed event sequence, undone one step at a time, must restore
    each exact prior `GameState` — including across a reload (`new_load`).
    """
    items = (ItemCounts.of(magnifying_glass=1), ItemCounts.empty())
    s = _session(_state(1, 1, items=items))
    snapshots = [s.state]

    s.record_glass(Shell.LIVE)
    snapshots.append(s.state)

    s.record_shot(at_self=False, shell=Shell.LIVE)
    snapshots.append(s.state)

    s.new_load(live=2, blank=1)
    snapshots.append(s.state)

    s.record_shot(at_self=True, shell=Shell.BLANK)
    snapshots.append(s.state)

    s.edit_hp(Player.DEALER, 1)
    snapshots.append(s.state)

    # Undo back through every step, including undo-past-a-reload.
    for expected in reversed(snapshots[:-1]):
        restored = s.undo()
        assert restored == expected

    assert not s.can_undo()
    with pytest.raises(NoUndoHistoryError):
        s.undo()


def test_undo_unbounded_history_depth():
    """History has no cap: 50 events, then 50 undos, exactly restores the start."""
    start = _state(1, 1)
    s = _session(start)
    for _ in range(50):
        s.new_load(live=1, blank=1)
    assert len(s._history) == 50
    for _ in range(50):
        s.undo()
    assert not s.can_undo()
    assert s.state == start


# ---------------------------------------------------------------------------
# dealer_knows collapse (CLAUDE.md non-negotiable #5; docs/dealer-knowledge.md)
# ---------------------------------------------------------------------------


def test_glass_result_does_not_enter_dealer_knows():
    items = (ItemCounts.of(magnifying_glass=1), ItemCounts.empty())
    s = _session(_state(1, 1, items=items, turn=Player.PLAYER))
    s.record_glass(Shell.LIVE)
    assert s.state.chamber.slots[0] == Shell.LIVE
    assert s.state.dealer_knows == frozenset()


def test_phone_result_does_not_enter_dealer_knows():
    items = (ItemCounts.of(burner_phone=1), ItemCounts.empty())
    s = _session(_state(1, 2, items=items, turn=Player.PLAYER))
    s.record_phone(1, Shell.BLANK)
    assert s.state.chamber.slots[1] == Shell.BLANK
    assert s.state.dealer_knows == frozenset()


def test_dealer_info_action_enters_dealer_knows_without_resolving_for_us():
    s = _session(
        _state(
            1,
            2,
            turn=Player.DEALER,
            items=(ItemCounts.empty(), ItemCounts.of(magnifying_glass=1)),
        )
    )
    s.record_dealer_info_action(1)
    assert s.state.dealer_knows == frozenset({1})
    # Unresolved for us: the Dealer's own private information.
    assert s.state.chamber.slots[1] is None


def test_dealer_info_action_consumes_the_dealer_item():
    """The Dealer spends the glass it just used.

    Leaving the count untouched keeps crediting the Dealer with an item it
    has already spent, and the Dealer's inventory is a real input to its
    policy: a swept sample of 120 random positions found the count changing
    `P(win)` in 52 of them, by as much as 0.33.
    """
    s = _session(
        _state(
            2,
            1,
            turn=Player.DEALER,
            items=(ItemCounts.empty(), ItemCounts.of(magnifying_glass=2)),
        )
    )
    s.record_dealer_info_action(0)
    assert s.state.items_of(Player.DEALER)[Item.MAGNIFYING_GLASS] == 1
    assert s.state.items_used_this_turn == 1
    # And it is refused once the Dealer has none left.
    s.record_dealer_info_action(0)
    assert s.state.items_of(Player.DEALER)[Item.MAGNIFYING_GLASS] == 0
    with pytest.raises(SessionError):
        s.record_dealer_info_action(0)


def test_dealer_info_action_never_resolves_a_slot_for_us():
    """The knowledge-leak regression guard (CLAUDE.md non-negotiable 5).

    Routing a Dealer Glass through `record_glass` would resolve slot 0 in
    *our* chamber from information we never saw, and would leave
    `dealer_knows` empty — both wrong, and in opposite directions.
    """
    st = _state(
        2,
        1,
        turn=Player.DEALER,
        items=(ItemCounts.empty(), ItemCounts.of(magnifying_glass=1)),
    )
    leaked = _session(st)
    leaked.record_glass(Shell.LIVE)
    assert leaked.state.chamber.slots[0] is not None  # the defect, for contrast
    assert leaked.state.dealer_knows == frozenset()

    correct = _session(st)
    correct.record_dealer_info_action(0)
    assert correct.state.chamber.slots == st.chamber.slots  # nothing learned
    assert correct.state.dealer_knows == frozenset({0})


def test_shot_fired_by_dealer_pops_slot_and_renumbers_dealer_knows():
    """A shell the Dealer fired resolves+pops slot 0 (public knowledge) via
    the ordinary `apply()` transition, and any `dealer_knows` indices above
    it renumber down — exercised here starting from a state where the
    Dealer already privately knows a later slot.
    """
    s = _session(_state(1, 2, turn=Player.DEALER, dealer_knows=frozenset({2})))
    s.record_shot(at_self=True, shell=Shell.BLANK)
    # Slot 2 shifts down to slot 1 after the pop.
    assert s.state.dealer_knows == frozenset({1})


# ---------------------------------------------------------------------------
# Desync detection (NoMatchingOutcomeError)
# ---------------------------------------------------------------------------


def test_recording_a_shell_the_chamber_rules_out_raises():
    s = _session(_state(0, 1, turn=Player.PLAYER))  # guaranteed blank
    with pytest.raises(NoMatchingOutcomeError):
        s.record_shot(at_self=True, shell=Shell.LIVE)
    # State must be untouched by the failed attempt.
    assert s.state.chamber.slots == (Shell.BLANK,)
    assert not s.can_undo()


def test_glass_result_contradicting_known_slot_raises():
    items = (ItemCounts.of(magnifying_glass=1), ItemCounts.empty())
    state = _state(1, 0, items=items)  # slot 0 already deduced LIVE
    s = _session(state)
    assert s.state.chamber.slots[0] == Shell.LIVE
    with pytest.raises(NoMatchingOutcomeError):
        s.record_glass(Shell.BLANK)


# ---------------------------------------------------------------------------
# Edits: every field type, and invariant-violating edits raise
# ---------------------------------------------------------------------------


def test_edit_hp():
    s = _session(_state(1, 1))
    s.edit_hp(Player.PLAYER, 1)
    assert s.state.hp[Player.PLAYER] == 1
    s.undo()
    assert s.state.hp[Player.PLAYER] == 4


def test_edit_max_hp():
    s = _session(_state(1, 1, max_hp=4))
    s.edit_max_hp(6)
    assert s.state.max_hp == 6


def test_edit_item_count():
    s = _session(_state(1, 1))
    s.edit_item_count(Player.DEALER, Item.BEER, 3)
    assert s.state.items_of(Player.DEALER)[Item.BEER] == 3


def test_edit_sawed_and_cuffed():
    s = _session(_state(1, 1))
    s.edit_sawed(True)
    assert s.state.sawed is True
    s.edit_cuffed(Player.DEALER, True)
    assert s.state.cuffed[Player.DEALER] is True


def test_edit_turn():
    s = _session(_state(1, 1, turn=Player.PLAYER))
    s.edit_turn(Player.DEALER)
    assert s.state.turn == Player.DEALER


def test_edit_dealer_knows():
    s = _session(_state(1, 2))
    s.edit_dealer_knows(frozenset({0, 2}))
    assert s.state.dealer_knows == frozenset({0, 2})


def test_edit_chamber_composition():
    s = _session(_state(1, 1))
    s.edit_chamber((Shell.LIVE, None, None), unknown_live=0, unknown_blank=2)
    assert s.state.chamber.slots == (Shell.LIVE, Shell.BLANK, Shell.BLANK)  # deduced


def test_edit_chamber_invariant_violation_raises_and_does_not_corrupt_state():
    s = _session(_state(1, 1))
    before = s.state
    with pytest.raises(InvariantViolation):
        # slots.count(None) == 1, but pool == 3: invariant violated.
        s.edit_chamber((Shell.LIVE, None), unknown_live=2, unknown_blank=1)
    assert s.state == before
    assert not s.can_undo()  # the failed edit must not have pushed history


def test_edit_negative_item_count_raises_invariant_violation():
    s = _session(_state(1, 1))
    before = s.state
    with pytest.raises(InvariantViolation):
        s.edit_item_count(Player.PLAYER, Item.BEER, -1)
    assert s.state == before


# ---------------------------------------------------------------------------
# New load / new round
# ---------------------------------------------------------------------------


def test_new_load_carries_health_resets_chamber_and_items():
    items = (ItemCounts.of(beer=2), ItemCounts.empty())
    s = _session(_state(1, 1, hp=(2, 3), max_hp=4, items=items, sawed=True))
    s.new_load(live=3, blank=2)
    assert s.state.hp == (2, 3)
    assert s.state.max_hp == 4
    assert len(s.state.chamber.slots) == 5
    assert s.state.chamber.unknown_live == 3
    assert s.state.sawed is False
    assert s.state.items[0].total() == 0


def test_new_round_resets_health_to_max_hp():
    s = _session(_state(1, 1, hp=(1, 4), max_hp=4))
    s.new_round(live=2, blank=2, max_hp=3)
    assert s.state.hp == (3, 3)
    assert s.state.max_hp == 3


# ---------------------------------------------------------------------------
# Adrenaline steal
# ---------------------------------------------------------------------------


def test_steal_deterministic_item():
    items = (ItemCounts.of(adrenaline=1), ItemCounts.of(handsaw=1))
    s = _session(_state(1, 1, items=items, turn=Player.PLAYER))
    s.steal(Item.HANDSAW)
    assert s.state.sawed is True
    assert s.state.items_of(Player.DEALER)[Item.HANDSAW] == 0


def test_steal_beer_needs_shell():
    items = (ItemCounts.of(adrenaline=1), ItemCounts.of(beer=1))
    s = _session(_state(1, 1, items=items, turn=Player.PLAYER))
    s.steal(Item.BEER, shell=Shell.LIVE)
    # Slot 0 (LIVE) popped and the transferred Beer is spent; one BLANK left,
    # deduced closed since the live pool is now empty.
    assert s.state.chamber.slots == (Shell.BLANK,)
    assert s.state.items_of(Player.DEALER)[Item.BEER] == 0


# ---------------------------------------------------------------------------
# Event log (operator design decision: plain-language narration)
# ---------------------------------------------------------------------------


def test_log_records_plain_language_events():
    items = (ItemCounts.of(magnifying_glass=1), ItemCounts.empty())
    s = _session(_state(1, 1, items=items))
    s.record_glass(Shell.LIVE)
    assert s.log[-1] == "you used GLASS → LIVE"


def test_undo_appends_a_reversal_narration_not_just_pops_log():
    items = (ItemCounts.of(magnifying_glass=1), ItemCounts.empty())
    s = _session(_state(1, 1, items=items))
    s.record_glass(Shell.LIVE)
    before_len = len(s.log)
    s.undo()
    assert len(s.log) == before_len + 1
    assert "reverted" in s.log[-1]
    assert "GLASS" in s.log[-1]


def test_recent_log_returns_last_n_entries():
    s = _session(_state(1, 1))
    for _ in range(8):
        s.new_load(live=1, blank=1)
    recent = s.recent_log(5)
    assert len(recent) == 5
    assert recent == tuple(s.log[-5:])
