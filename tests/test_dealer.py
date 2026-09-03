"""Tests for buckshotcalc.engine.dealer (SPEC.md §3.3, §3.4, M3 acceptance)."""

from __future__ import annotations

import random
import tomllib
from pathlib import Path

import pytest

from buckshotcalc.engine.actions import Action, ActionKind
from buckshotcalc.engine.dealer import dealer_step, dealer_view
from buckshotcalc.engine.rules import Rules, default_rules, load_rules
from buckshotcalc.engine.state import (
    ChamberState,
    GameState,
    Item,
    ItemCounts,
    Player,
    Shell,
)

RULES = default_rules()
REAL_RULES_PATH = Path(__file__).resolve().parent.parent / "buckshotcalc" / "rules.toml"


def make_state(
    slots,
    unknown_live,
    unknown_blank,
    hp=(3, 3),
    max_hp=3,
    turn=Player.DEALER,
    items=None,
    sawed=False,
    cuffed=(False, False),
    dealer_knows=frozenset(),
) -> GameState:
    chamber = ChamberState.create(tuple(slots), unknown_live, unknown_blank)
    return GameState.create(
        chamber,
        hp,
        max_hp,
        turn,
        items=items,
        sawed=sawed,
        cuffed=cuffed,
        dealer_knows=dealer_knows,
    )


def dealer_items(**by_config_name: int) -> tuple[ItemCounts, ItemCounts]:
    """(player items empty, dealer items as given)."""
    return (ItemCounts.empty(), ItemCounts.of(**by_config_name))


def with_player_items(dealer_kwargs: dict, player_kwargs: dict) -> tuple[ItemCounts, ItemCounts]:
    return (ItemCounts.of(**player_kwargs), ItemCounts.of(**dealer_kwargs))


def sequence_weights(
    state: GameState, rules: Rules = RULES
) -> dict[tuple[Action, ...], float]:
    """Total weight per distinct action *sequence* across `dealer_step`'s branches.

    Branches carry sequences because the handsaw and its shot are one atomic
    step (see `dealer.py`'s module docstring); every other decision is a
    one-element sequence.
    """
    branches = dealer_step(state, rules)
    assert sum(w for w, _, _ in branches) == pytest.approx(1.0)
    by_seq: dict[tuple[Action, ...], float] = {}
    for w, actions, _ in branches:
        by_seq[actions] = by_seq.get(actions, 0.0) + w
    return by_seq


def only_action(state: GameState, rules: Rules = RULES):
    """dealer_step's branches, asserting every branch is the same single Action."""
    branches = dealer_step(state, rules)
    total = sum(w for w, _, _ in branches)
    assert total == pytest.approx(1.0)
    sequences = {a for _, a, _ in branches}
    assert len(sequences) == 1, f"expected one action across branches, got {sequences}"
    actions = sequences.pop()
    assert len(actions) == 1, f"expected a single action, got the sequence {actions}"
    return actions[0], branches


def action_weights(state: GameState, rules: Rules = RULES) -> dict[Action, float]:
    """Total weight per distinct `Action`, for states with no atomic sequences."""
    by_seq = sequence_weights(state, rules)
    assert all(len(seq) == 1 for seq in by_seq), (
        f"action_weights: state produced multi-action sequences {list(by_seq)}; "
        "use sequence_weights instead"
    )
    return {seq[0]: w for seq, w in by_seq.items()}


# ---------------------------------------------------------------------------
# §7.3 leak test — the important one.
# ---------------------------------------------------------------------------


def test_leak_test_own_glass_does_not_inform_the_dealer():
    """docs/dealer-knowledge.md addendum's worked example.

    Load L1 B2. We glass slot 0: LIVE. Our own `deduce()` then resolves the
    whole chamber for us. The Dealer knows only the multiset {L, B, B} and
    nothing else — its p_live on slot 0 must still be exactly 1/3, and it
    must not "know" the chambered shell. An implementation that reads
    `state.chamber.slots` to decide Dealer knowledge fails this.
    """
    chamber = ChamberState.create((Shell.LIVE, Shell.BLANK, Shell.BLANK), 0, 0)
    state = GameState.create(chamber, (3, 3), 3, Player.DEALER, dealer_knows=frozenset())

    # Sanity: our own knowledge really is total (the glass-then-deduce effect).
    assert all(s is not None for s in state.chamber.slots)

    view = dealer_view(state, RULES)
    assert view.slots[0] is None, "the Dealer must not know the chambered shell"
    assert view.p_live() == pytest.approx(1.0 / 3.0)


# ---------------------------------------------------------------------------
# knows_shell_when_one_remains falls out of closure, no special-casing.
# ---------------------------------------------------------------------------


def test_one_shell_left_live_closure_gives_certain_shot_at_player():
    state = make_state((None,), unknown_live=1, unknown_blank=0)
    view = dealer_view(state, RULES)
    assert view.slots[0] == Shell.LIVE
    action, _ = only_action(state)
    assert action == Action(ActionKind.SHOOT_OPPONENT)


def test_one_shell_left_blank_closure_gives_certain_self_shot():
    state = make_state((None,), unknown_live=0, unknown_blank=1)
    view = dealer_view(state, RULES)
    assert view.slots[0] == Shell.BLANK
    action, _ = only_action(state)
    assert action == Action(ActionKind.SHOOT_SELF)


# ---------------------------------------------------------------------------
# Shooting decision / exploitable consequences (SPEC.md §3.3)
# ---------------------------------------------------------------------------


def test_more_blanks_than_lives_shoots_self():
    """SPEC.md §3.3 exploit: with more blanks than lives, the Dealer shoots itself."""
    state = make_state((None, None, None), unknown_live=1, unknown_blank=2)
    action, _ = only_action(state)
    assert action == Action(ActionKind.SHOOT_SELF)


def test_more_lives_than_blanks_shoots_player():
    state = make_state((None, None, None), unknown_live=2, unknown_blank=1)
    action, _ = only_action(state)
    assert action == Action(ActionKind.SHOOT_OPPONENT)


def test_equal_unknown_is_a_coinflip():
    state = make_state((None, None), unknown_live=1, unknown_blank=1)
    weights = action_weights(state)
    assert set(weights) == {Action(ActionKind.SHOOT_SELF), Action(ActionKind.SHOOT_OPPONENT)}
    p = RULES.dealer.unknown_shell_equal_coinflip
    assert weights[Action(ActionKind.SHOOT_OPPONENT)] == pytest.approx(p)
    assert weights[Action(ActionKind.SHOOT_SELF)] == pytest.approx(1.0 - p)


# ---------------------------------------------------------------------------
# Per-item IF-AND-ONLY-IF conditions
# ---------------------------------------------------------------------------


def test_handcuffs_always_fires_when_held_and_opponent_uncuffed():
    state = make_state(
        (None, None), unknown_live=1, unknown_blank=1, items=dealer_items(handcuffs=1)
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.HANDCUFFS)


def test_handcuffs_does_not_fire_when_opponent_already_cuffed():
    state = make_state(
        (None, None),
        unknown_live=1,
        unknown_blank=1,
        items=dealer_items(handcuffs=1),
        cuffed=(True, False),
    )
    weights = action_weights(state)
    assert Action(ActionKind.USE, Item.HANDCUFFS) not in weights


def test_cigarettes_fire_below_max_hp():
    state = make_state(
        (None,),
        unknown_live=1,
        unknown_blank=0,
        hp=(3, 2),
        max_hp=3,
        items=dealer_items(cigarettes=1),
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.CIGARETTES)


def test_cigarettes_do_not_fire_at_max_hp():
    state = make_state(
        (None,),
        unknown_live=1,
        unknown_blank=0,
        hp=(3, 3),
        max_hp=3,
        items=dealer_items(cigarettes=1),
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.CIGARETTES)


def test_medicine_fires_below_max_hp_and_hp_at_least_two():
    state = make_state(
        (None,),
        unknown_live=1,
        unknown_blank=0,
        hp=(3, 2),
        max_hp=3,
        items=dealer_items(expired_medicine=1),
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.EXPIRED_MEDICINE)


def test_medicine_never_risks_self_kill_at_hp_one():
    state = make_state(
        (None,),
        unknown_live=1,
        unknown_blank=0,
        hp=(3, 1),
        max_hp=3,
        items=dealer_items(expired_medicine=1),
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.EXPIRED_MEDICINE)


def test_glass_fires_when_chambered_shell_unknown():
    state = make_state(
        (None, None), unknown_live=1, unknown_blank=1, items=dealer_items(magnifying_glass=1)
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.MAGNIFYING_GLASS)


def test_glass_does_not_fire_once_dealer_already_knows():
    """Dealer_knows={0} with the value resolved for us too (simulating a prior
    Dealer glass use whose answer we then observed)."""
    state = make_state(
        (Shell.LIVE, None),
        unknown_live=0,
        unknown_blank=1,
        items=dealer_items(magnifying_glass=1),
        dealer_knows=frozenset({0}),
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.MAGNIFYING_GLASS)


def test_burner_phone_fires_when_future_shell_unresolved():
    state = make_state(
        (None, None), unknown_live=1, unknown_blank=1, items=dealer_items(burner_phone=1)
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.BURNER_PHONE)


def test_burner_phone_does_not_fire_with_no_future_slot():
    state = make_state((None,), unknown_live=1, unknown_blank=0, items=dealer_items(burner_phone=1))
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.BURNER_PHONE)


def test_beer_fires_when_unknown():
    state = make_state((None, None), unknown_live=1, unknown_blank=1, items=dealer_items(beer=1))
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.BEER)


def test_beer_fires_when_knows_blank():
    state = make_state(
        (Shell.BLANK,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(beer=1),
        dealer_knows=frozenset({0}),
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.BEER)


def test_beer_does_not_fire_when_knows_live():
    state = make_state(
        (Shell.LIVE,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(beer=1),
        dealer_knows=frozenset({0}),
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.BEER)


def test_inverter_fires_only_when_knows_blank():
    state = make_state(
        (Shell.BLANK,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(inverter=1),
        dealer_knows=frozenset({0}),
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.INVERTER)


def test_inverter_does_not_fire_when_unknown():
    state = make_state(
        (None, None), unknown_live=1, unknown_blank=1, items=dealer_items(inverter=1)
    )
    weights = action_weights(state)
    assert Action(ActionKind.USE, Item.INVERTER) not in weights


def test_inverter_does_not_fire_when_knows_live():
    state = make_state(
        (Shell.LIVE,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(inverter=1),
        dealer_knows=frozenset({0}),
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.INVERTER)


def test_handsaw_fires_when_deterministically_shooting_player():
    state = make_state(
        (Shell.LIVE,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(handsaw=1),
        dealer_knows=frozenset({0}),
    )
    weights = sequence_weights(state)
    # The saw and the shot it was taken for are emitted as one atomic step.
    assert weights == {
        (Action(ActionKind.USE, Item.HANDSAW), Action(ActionKind.SHOOT_OPPONENT)): 1.0
    }


def test_handsaw_does_not_fire_when_shooting_self():
    state = make_state(
        (Shell.BLANK,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(handsaw=1),
        dealer_knows=frozenset({0}),
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.SHOOT_SELF)


SAW = Action(ActionKind.USE, Item.HANDSAW)


def test_handsaw_coinflip_case_splits_consistently():
    """Ambiguous (equal unknown) case: the coinflip is resolved ONCE.

    With weight p the Dealer commits to shooting the player, so it saws and
    shoots the player in one atomic step. With weight 1-p it commits to
    shooting itself, so the saw never fires at all (SPEC.md §3.3: the saw is
    used IFF it intends to shoot the player).
    """
    state = make_state(
        (None, None), unknown_live=1, unknown_blank=1, items=dealer_items(handsaw=1)
    )
    weights = sequence_weights(state)
    p = RULES.dealer.unknown_shell_equal_coinflip
    assert weights.get((SAW, Action(ActionKind.SHOOT_OPPONENT)), 0.0) == pytest.approx(p)
    assert weights.get((Action(ActionKind.SHOOT_SELF),), 0.0) == pytest.approx(1.0 - p)


def test_handsaw_is_never_followed_by_a_self_shot():
    """Regression: the Dealer must never saw and then shoot itself.

    The saw fires only because the intent resolved to "shoot the player". An
    earlier implementation returned the saw and let the next `dealer_step`
    re-derive that intent from scratch, so in the coinflip case the Dealer
    shot *itself* half the time with the saw still active — taking doubled
    self-damage the policy never chose, and inflating P(win) exactly where
    even loads make coinflips common.

    Checked two ways: no emitted sequence pairs a saw with a self-shot, and
    no successor of a sawing branch is left mid-turn holding a live saw.
    """
    state = make_state(
        (None, None), unknown_live=1, unknown_blank=1, items=dealer_items(handsaw=1)
    )
    for _, actions, successor in dealer_step(state, RULES):
        if SAW in actions:
            assert Action(ActionKind.SHOOT_SELF) not in actions, (
                f"Dealer sawed and then shot itself: {actions}"
            )
            assert actions[-1] == Action(ActionKind.SHOOT_OPPONENT)
            # The step is atomic: the saw is spent, never handed back live.
            assert not successor.sawed


def test_post_saw_invariant_no_item_fires_after_the_saw():
    """SPEC.md §3.4 puts the handsaw last because it depends on the shot
    decision every prior step informs. Sawing mutates only `sawed`, which can
    never *enable* a condition — so once the saw fires, the next action is the
    shot, with nothing in between. Asserted directly over a Dealer holding a
    full rack, so every earlier condition has a chance to fire late.
    """
    state = make_state(
        (Shell.LIVE,),
        unknown_live=0,
        unknown_blank=0,
        items=dealer_items(
            handsaw=1, cigarettes=1, handcuffs=1, beer=1, magnifying_glass=1, inverter=1
        ),
        hp=(3, 3),
        max_hp=3,
        dealer_knows=frozenset({0}),
    )
    for _, actions, _ in dealer_step(state, RULES):
        if SAW in actions:
            assert actions[actions.index(SAW) + 1 :] == (
                Action(ActionKind.SHOOT_OPPONENT),
            ), f"an item fired between the saw and the shot: {actions}"


def test_adrenaline_wants_item_whose_condition_fires():
    items = with_player_items({"adrenaline": 1}, {"cigarettes": 1})
    state = make_state(
        (None,), unknown_live=1, unknown_blank=0, hp=(3, 2), max_hp=3, items=items
    )
    action, _ = only_action(state)
    assert action == Action(ActionKind.USE, Item.ADRENALINE, Item.CIGARETTES)


def test_adrenaline_does_not_want_item_whose_condition_is_false():
    """Player holds cigarettes, but the Dealer is at max HP: it would not use
    cigarettes itself, so it does not want them via Adrenaline either."""
    items = with_player_items({"adrenaline": 1}, {"cigarettes": 1})
    state = make_state(
        (None,), unknown_live=1, unknown_blank=0, hp=(3, 3), max_hp=3, items=items
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.ADRENALINE)


def test_adrenaline_does_not_want_item_already_held():
    """Dealer already holds cigarettes (hp at max so its own condition is
    moot); it must not steal a second copy via Adrenaline."""
    items = with_player_items({"adrenaline": 1}, {"cigarettes": 1, "adrenaline": 1})
    state = make_state(
        (None,), unknown_live=1, unknown_blank=0, hp=(3, 3), max_hp=3, items=items
    )
    action, _ = only_action(state)
    assert action != Action(ActionKind.USE, Item.ADRENALINE)


# ---------------------------------------------------------------------------
# Lazy branching — hand-computed.
# ---------------------------------------------------------------------------


def test_lazy_branching_hand_computed():
    """0 in dealer_knows, slot 0 unresolved for us: the returned distribution
    must be the belief-weighted mixture of the two observable continuations.

    Chamber L1 B1 (slot 0 unresolved for both). Dealer resolved slot 0 itself
    (e.g. its own Magnifying Glass) but we never observed the answer, so
    `dealer_knows = {0}` while `state.chamber.slots[0] is None`.

    By hand: p_live = 1/2.
      - BLANK branch (weight 0.5): Dealer knows blank -> shoots itself, no
        damage, turn retained (a fresh turn for the same mover).
      - LIVE branch (weight 0.5): Dealer knows live -> shoots the player,
        1 damage, turn passes.
    """
    state = make_state((None, None), unknown_live=1, unknown_blank=1, dealer_knows=frozenset({0}))
    branches = dealer_step(state, RULES)
    assert sum(w for w, _, _ in branches) == pytest.approx(1.0)

    by_action: dict[Action, list] = {}
    for w, actions, s in branches:
        assert len(actions) == 1, f"expected single actions here, got {actions}"
        by_action.setdefault(actions[0], []).append((w, s))

    assert set(by_action) == {Action(ActionKind.SHOOT_SELF), Action(ActionKind.SHOOT_OPPONENT)}

    (w_self, s_self) = by_action[Action(ActionKind.SHOOT_SELF)][0]
    assert w_self == pytest.approx(0.5)
    assert s_self.hp == (3, 3)  # blank: no damage
    assert s_self.turn == Player.DEALER  # retained (fresh turn, same mover)

    (w_opp, s_opp) = by_action[Action(ActionKind.SHOOT_OPPONENT)][0]
    assert w_opp == pytest.approx(0.5)
    assert s_opp.hp == (3 - RULES.turns.base_damage, 3)  # live: player damaged
    assert s_opp.turn == Player.PLAYER  # turn passes


# ---------------------------------------------------------------------------
# Priority order is config-driven.
# ---------------------------------------------------------------------------


def _dump_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return f'"{value}"'
    if isinstance(value, list):
        return "[" + ", ".join(_dump_value(v) for v in value) + "]"
    raise TypeError(f"cannot dump {value!r}")


def _dump_toml(data: dict, prefix: str = "") -> str:
    lines = []
    scalars = {k: v for k, v in data.items() if not isinstance(v, dict)}
    tables = {k: v for k, v in data.items() if isinstance(v, dict)}
    for key, value in scalars.items():
        lines.append(f"{key} = {_dump_value(value)}")
    for key, value in tables.items():
        full_key = f"{prefix}.{key}" if prefix else key
        lines.append(f"\n[{full_key}]")
        lines.append(_dump_toml(value, full_key))
    return "\n".join(lines)


def _rules_with_priority(tmp_path: Path, priority: list[str]):
    with REAL_RULES_PATH.open("rb") as f:
        data = tomllib.load(f)
    data["dealer"]["item_priority"] = priority
    path = tmp_path / "rules.toml"
    path.write_text(_dump_toml(data))
    return load_rules(path)


def test_priority_order_is_config_driven(tmp_path: Path):
    # Both handcuffs and cigarettes conditions fire.
    state = make_state(
        (None,),
        unknown_live=1,
        unknown_blank=0,
        hp=(3, 2),
        max_hp=3,
        items=dealer_items(handcuffs=1, cigarettes=1),
    )

    handcuffs_first = _rules_with_priority(
        tmp_path,
        [
            "handcuffs",
            "cigarettes",
            "expired_medicine",
            "magnifying_glass",
            "burner_phone",
            "beer",
            "adrenaline",
            "inverter",
            "handsaw",
        ],
    )
    action, _ = only_action(state, handcuffs_first)
    assert action == Action(ActionKind.USE, Item.HANDCUFFS)

    second_dir = tmp_path / "b"
    second_dir.mkdir()
    cigarettes_first = _rules_with_priority(
        second_dir,
        [
            "cigarettes",
            "handcuffs",
            "expired_medicine",
            "magnifying_glass",
            "burner_phone",
            "beer",
            "adrenaline",
            "inverter",
            "handsaw",
        ],
    )
    action2, _ = only_action(state, cigarettes_first)
    assert action2 == Action(ActionKind.USE, Item.CIGARETTES)
    assert action != action2


# ---------------------------------------------------------------------------
# Weights sum to 1.0 across a randomized sweep.
# ---------------------------------------------------------------------------


def _random_state(rng: random.Random) -> GameState:
    n = rng.randint(1, 5)
    n_resolved = rng.randint(0, n)
    resolved_idx = set(rng.sample(range(n), n_resolved))
    slots = []
    live_used = blank_used = 0
    for i in range(n):
        if i in resolved_idx:
            shell = rng.choice([Shell.LIVE, Shell.BLANK])
            slots.append(shell)
            if shell == Shell.LIVE:
                live_used += 1
            else:
                blank_used += 1
        else:
            slots.append(None)
    unknown_live = rng.randint(0, 3)
    unknown_blank = rng.randint(0 if unknown_live > 0 else 1, 3)
    pool = unknown_live + unknown_blank
    unresolved_count = n - len(resolved_idx)
    if pool != unresolved_count:
        # Force consistency with the invariant cheaply: rebuild pool to match.
        if unresolved_count == 0:
            unknown_live = unknown_blank = 0
        else:
            unknown_live = rng.randint(0, unresolved_count)
            unknown_blank = unresolved_count - unknown_live

    max_hp = rng.choice([2, 3, 4])
    hp = (rng.randint(1, max_hp), rng.randint(1, max_hp))
    dealer_counts = {
        name: rng.randint(0, 1)
        for name in (
            "handcuffs",
            "cigarettes",
            "expired_medicine",
            "magnifying_glass",
            "burner_phone",
            "beer",
            "adrenaline",
            "inverter",
            "handsaw",
        )
    }
    dealer_knows = frozenset(i for i in resolved_idx if rng.random() < 0.5) | (
        {0} if n > 0 and rng.random() < 0.3 else set()
    )
    dealer_knows = frozenset(i for i in dealer_knows if i < n)

    return make_state(
        tuple(slots),
        unknown_live,
        unknown_blank,
        hp=hp,
        max_hp=max_hp,
        items=dealer_items(**dealer_counts),
        cuffed=(rng.random() < 0.2, False),
        dealer_knows=dealer_knows,
    )


def test_dealer_step_weights_sum_to_one_randomized():
    rng = random.Random(1234)
    for _ in range(200):
        state = _random_state(rng)
        branches = dealer_step(state, RULES)
        total = sum(w for w, _, _ in branches)
        assert total == pytest.approx(1.0, abs=1e-9)
        for w, _, _ in branches:
            assert 0.0 <= w <= 1.0 + 1e-9


# ---------------------------------------------------------------------------
# Termination: a full rack must still end in a shot.
# ---------------------------------------------------------------------------


def test_full_rack_terminates_in_a_shot():
    items = with_player_items(
        {
            "cigarettes": 1,
            "handcuffs": 1,
            "beer": 1,
            "handsaw": 1,
            "magnifying_glass": 1,
            "adrenaline": 1,
            "expired_medicine": 1,
            "burner_phone": 1,
            "inverter": 1,
        },
        {"beer": 1},
    )
    state = make_state(
        (None, None, None, None), unknown_live=2, unknown_blank=2, hp=(3, 3), max_hp=4, items=items
    )

    for _step in range(40):
        branches = dealer_step(state, RULES)
        total = sum(w for w, _, _ in branches)
        assert total == pytest.approx(1.0)
        weight, actions, successor = max(branches, key=lambda b: b[0])
        if any(
            a.kind in (ActionKind.SHOOT_SELF, ActionKind.SHOOT_OPPONENT) for a in actions
        ):
            return
        if successor.chamber.is_empty or successor.winner() is not None:
            return
        state = successor
        if state.turn is not Player.DEALER:
            # Turn passed without a shot only via the cuff bounce-back, which
            # returns the turn to the same mover with a fresh budget -- but a
            # shot is what ends the loop for this test, so this should not
            # happen while the chamber still holds shells.
            return
    pytest.fail("dealer did not terminate in a shot within 40 steps")
