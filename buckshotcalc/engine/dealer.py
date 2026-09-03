"""The Dealer's deterministic policy (SPEC.md §3.3, §3.4).

Pure stdlib. This module answers two questions, and only two:

1. `dealer_view` — what does the Dealer *believe* about the chamber right now?
   Never derived from `state.chamber.slots` directly (that is *our* view and
   may know strictly more than the Dealer, e.g. via our own Magnifying Glass —
   see `docs/dealer-knowledge.md`'s addendum). Built instead from public
   knowledge (revealed totals) plus whatever `state.dealer_knows` resolves.
2. `dealer_step` — given that belief, which action (or short atomic sequence
   of actions) does the Dealer's policy take next, and with what
   probability-weighted successor states?

A branch carries a *sequence* of actions rather than a single one because the
handsaw and the shot it was taken for are indivisible: the saw fires IFF the
Dealer intends to shoot the player (SPEC.md §3.3), so letting the caller come
back for the shot separately would re-derive that intent and, in the coinflip
case, contradict it. M4's solver consumes the terminal `GameState`; the TUI's
"projected line of play" panel (SPEC.md §8) renders the sequence.

`docs/dealer-knowledge.md` is binding here: lazy branching (only at slot 0,
only when the Dealer's decision actually consults a value we lack) is the only
place `dealer_step` opens a chance node over *our* knowledge; everything else
routes through `buckshotcalc.engine.actions.apply`, never reimplemented here.
"""

from __future__ import annotations

from buckshotcalc.engine.actions import (
    Action,
    ActionKind,
    apply,
    item_cap_reached,
    legal_actions,
)
from buckshotcalc.engine.rules import Rules
from buckshotcalc.engine.state import ChamberState, GameState, Item, Player, Shell

DealerBranch = tuple[float, tuple[Action, ...], GameState]


# ---------------------------------------------------------------------------
# dealer_view — the Dealer's own belief about the chamber
# ---------------------------------------------------------------------------


def dealer_view(state: GameState, rules: Rules) -> ChamberState:
    """The Dealer's belief about `state.chamber` (docs/dealer-knowledge.md addendum).

    Three tiers of knowledge exist: public (the revealed load totals — every
    shell fired or ejected is observed by both sides), ours privately, and the
    Dealer's privately. `state.chamber.slots` conflates the first two — it is
    *our* view — so reading it here would leak our private knowledge into the
    Dealer's decisions (SPEC.md §7.3's cardinal error; worked example in the
    addendum: our own Magnifying Glass can make our `deduce()` resolve the
    whole chamber while the Dealer still knows only the multiset).

    Built instead as: same length as `state.chamber`; resolved at exactly the
    indices in `state.dealer_knows`, each value taken from
    `state.chamber.slots[i]` and skipped if that index is *itself* unresolved
    for us (SPEC.md §15.9's documented default for the Dealer's own private
    Burner Phone future-slot knowledge — see the residual note there); pool =
    the public remaining totals minus the shells at those resolved indices;
    then `deduce()`, the Dealer counting for itself. This subsumes
    `knows_shell_when_one_remains` for free.
    """
    chamber = state.chamber
    n = len(chamber.slots)
    total_live = chamber.total_live()
    total_blank = chamber.total_blank()

    resolved: dict[int, Shell] = {}
    if rules.dealer.knows_shell_after_own_magnifying_glass:
        for i in state.dealer_knows:
            if i >= n:
                continue
            value = chamber.slots[i]
            if value is None:
                # Unresolved for us too: the Dealer's own private future-slot
                # knowledge (its Burner Phone) that we never observed. Per
                # SPEC.md §15.9 it contributes nothing here — it only enters
                # `dealer_view` once it reaches slot 0, where `dealer_step`'s
                # lazy branch supplies the value for both sides at once.
                continue
            resolved[i] = value

    slots = tuple(resolved.get(i) for i in range(n))
    pool_live = total_live - sum(1 for v in resolved.values() if v is Shell.LIVE)
    pool_blank = total_blank - sum(1 for v in resolved.values() if v is Shell.BLANK)
    view = ChamberState(slots, pool_live, pool_blank)

    if rules.dealer.knows_shell_when_one_remains:
        pre_slot0 = slots[0] if n > 0 else None
        view = view.deduce()
        if n > 0 and pre_slot0 is None and view.slots[0] is not None:
            # Public count-closure alone resolved the chambered shell for the
            # Dealer, without slot 0 being in `resolved` above. The addendum
            # argues this can only happen once *our* knowledge has already
            # resolved slot 0 too: `resolved` is built only from indices that
            # are non-None for us, so the Dealer's pool is always a superset
            # of ours, and a Dealer-side collapse to a single shell type
            # forces the same collapse on our own (already-deduce-closed)
            # chamber. Verified here, not merely assumed — a failure of this
            # assertion is a counterexample to the note and must be reported,
            # not silently worked around.
            assert chamber.slots[0] is not None, (
                "dealer_view: public closure resolved slot 0 for the Dealer "
                "while it is still unresolved for us — counterexample to "
                "docs/dealer-knowledge.md's addendum"
            )
    return view


# ---------------------------------------------------------------------------
# The shooting decision (SPEC.md §3.3) — reused verbatim by the handsaw.
# ---------------------------------------------------------------------------


def _shot_distribution(view: ChamberState, rules: Rules) -> tuple[tuple[float, Player], ...]:
    """Who the Dealer's shot targets, and with what probability, given `view`.

    `Player.PLAYER` means "shoot the operator"; `Player.DEALER` means "shoot
    itself". Pure function of `view` alone — reused unchanged for the handsaw
    condition (SPEC.md §3.4: it "depends on the shooting decision").

    `rules.dealer.unknown_shell_equal_coinflip` is read as P(shoot player);
    the value is symmetric (0.5) today so this reading is unverified but
    inconsequential — flagged in the milestone report.
    """
    d = rules.dealer
    slot0 = view.slots[0] if len(view) > 0 else None
    if slot0 is not None:
        return ((1.0, Player.PLAYER if slot0 == Shell.LIVE else Player.DEALER),)

    live = view.total_live()
    blank = view.total_blank()
    if live > blank and d.unknown_shell_more_live_shoots_player:
        return ((1.0, Player.PLAYER),)
    if blank > live and d.unknown_shell_more_blank_shoots_self:
        return ((1.0, Player.DEALER),)

    p = d.unknown_shell_equal_coinflip
    branches: list[tuple[float, Player]] = []
    if p > 0.0:
        branches.append((p, Player.PLAYER))
    if p < 1.0:
        branches.append((1.0 - p, Player.DEALER))
    return tuple(branches)


# ---------------------------------------------------------------------------
# Per-item IF-AND-ONLY-IF conditions (SPEC.md §3.3)
# ---------------------------------------------------------------------------


def _condition_fires(item: Item, state: GameState, view: ChamberState, rules: Rules) -> bool:
    """Whether `item`'s SPEC.md §3.3 usage condition holds right now.

    Does not check holding count, per-item precondition (e.g. handcuffs vs. an
    already-cuffed opponent), or the item-use cap — the caller filters those
    via `legal_actions`, the single source of truth for legality (never
    reimplemented here). ADRENALINE is handled separately (`_adrenaline_want`)
    because its condition is "wants an item", not a fixed predicate.
    """
    d = rules.dealer
    n = len(view)
    slot0 = view.slots[0] if n > 0 else None

    if item is Item.HANDCUFFS:
        return d.always_uses_handcuffs
    if item is Item.CIGARETTES:
        return d.uses_cigarettes_below_max_hp and state.hp_of(Player.DEALER) < state.max_hp
    if item is Item.EXPIRED_MEDICINE:
        hp = state.hp_of(Player.DEALER)
        return (
            d.medicine_requires_below_max_hp
            and hp < state.max_hp
            and hp >= d.medicine_requires_hp_at_least
        )
    if item is Item.MAGNIFYING_GLASS:
        return d.uses_glass_when_chambered_shell_unknown and slot0 is None
    if item is Item.BURNER_PHONE:
        return d.uses_burner_phone_when_future_shell_unknown and any(
            s is None for s in view.slots[1:]
        )
    if item is Item.BEER:
        return d.uses_beer_when_knows_blank_or_not_knows_live and slot0 != Shell.LIVE
    if item is Item.INVERTER:
        return d.uses_inverter_only_when_knows_blank and slot0 == Shell.BLANK
    if item is Item.HANDSAW:
        # "Wants" reading only (used by `_adrenaline_want`); the real firing
        # decision lives in `_evaluate_from`, which must branch on the
        # coinflip case rather than collapse it to a bool. Here — deciding
        # whether the Dealer *wants* a stolen handsaw via Adrenaline — a
        # judgment call: only an unambiguous "definitely shoots the player"
        # counts as wanting it; an ambiguous (coinflip) shot intent does not.
        # Undocumented by SPEC.md; flagged in the milestone report.
        dist = _shot_distribution(view, rules)
        return len(dist) == 1 and dist[0][1] is Player.PLAYER
    raise AssertionError(f"_condition_fires: unhandled item {item!r}")


def _adrenaline_want(
    state: GameState,
    view: ChamberState,
    rules: Rules,
    avail_actions: tuple[Action, ...],
) -> Item | None:
    """The item the Dealer's Adrenaline steals, or `None` if it wants nothing.

    SPEC.md §15.10: wants item X iff X is stealable (already filtered by
    `legal_actions`, which also excludes ADRENALINE-on-ADRENALINE), the Dealer
    does not already hold X, and X's own §3.3 condition currently fires — i.e.
    it steals what it would immediately use. Multiple wanted items: first in
    `Item` enum order (the same order `legal_actions` offers them in) — SPEC.md
    does not specify a tie-break, so this is a documented choice, not a rule.
    """
    d = rules.dealer
    dealer_items = state.items_of(Player.DEALER)
    stealable = [
        a.steal for a in avail_actions if a.item is Item.ADRENALINE and a.steal is not None
    ]
    for x in stealable:
        if d.adrenaline_requires_wanted_item_not_held and dealer_items[x] > 0:
            continue
        if d.adrenaline_wants_item_with_satisfied_condition and not _condition_fires(
            x, state, view, rules
        ):
            continue
        return x
    return None


# ---------------------------------------------------------------------------
# Priority walk (SPEC.md §3.4) — config-driven order, never hardcoded.
# ---------------------------------------------------------------------------


def _evaluate_from(
    state: GameState,
    view: ChamberState,
    rules: Rules,
    start: int,
    weight: float,
    committed_target: Player | None,
) -> list[DealerBranch]:
    """Walk `rules.dealer.item_priority` from index `start`, honouring config order.

    `committed_target` carries a shot-intent already resolved by an earlier
    handsaw evaluation in *this same decision* (its "doesn't fire" branch),
    so a later fallthrough to the shoot decision does not re-derive — and
    potentially contradict — the coinflip that decided the saw wasn't used.
    """
    priority = rules.dealer.item_priority
    avail_actions = legal_actions(state, rules)
    available_use_items = {a.item for a in avail_actions if a.kind is ActionKind.USE}

    for i in range(start, len(priority)):
        item = priority[i]

        if item is Item.HANDSAW:
            available = (
                item in available_use_items and rules.dealer.uses_handsaw_only_when_shooting_player
            )
            if not available:
                continue
            branches: list[DealerBranch] = []
            for w, target in _shot_distribution(view, rules):
                if target is Player.PLAYER:
                    saw = Action(ActionKind.USE, Item.HANDSAW)
                    for w2, s2 in apply(state, saw, rules):
                        # The saw and the shot it was taken for are ONE atomic
                        # step. Handing control back here would let the next
                        # `dealer_step` re-derive the intent from scratch and,
                        # in the coinflip case, shoot *itself* with the saw
                        # still active — double self-damage the policy never
                        # chose. Thread the resolved target through instead.
                        tail = _evaluate_from(s2, view, rules, 0, 1.0, Player.PLAYER)
                        if i == len(priority) - 1:
                            # SPEC.md §3.4's documented order puts the handsaw
                            # last precisely because it "depends on the
                            # shooting decision that all prior steps inform".
                            # Sawing mutates only `sawed`, which can never
                            # *enable* a condition — so re-walking fires
                            # nothing new and the tail is exactly the shot.
                            # Asserted rather than assumed. Skipped when the
                            # (config-driven, §15.2) order moves the saw off
                            # the end, where the argument no longer applies —
                            # `committed_target` keeps the result correct
                            # either way.
                            assert all(
                                len(acts) == 1
                                and acts[0].kind is ActionKind.SHOOT_OPPONENT
                                for _, acts, _ in tail
                            ), (
                                "post-saw invariant violated: an item condition "
                                f"fired after the handsaw — tail was {tail!r}"
                            )
                        for w3, tail_actions, s3 in tail:
                            branches.append(
                                (weight * w * w2 * w3, (saw, *tail_actions), s3)
                            )
                else:
                    # Intent resolved to "self" for this branch's weight: the
                    # saw does not fire (IFF), and the eventual shoot below
                    # must stay consistent with that resolved intent rather
                    # than re-flipping.
                    branches.extend(
                        _evaluate_from(state, view, rules, i + 1, weight * w, Player.DEALER)
                    )
            return branches

        if item is Item.ADRENALINE:
            if item not in available_use_items:
                continue
            steal = _adrenaline_want(state, view, rules, avail_actions)
            if steal is None:
                continue
            action = Action(ActionKind.USE, Item.ADRENALINE, steal)
            return [
                (weight * w2, (action,), s2) for w2, s2 in apply(state, action, rules)
            ]

        if item not in available_use_items:
            continue
        if not _condition_fires(item, state, view, rules):
            continue
        action = Action(ActionKind.USE, item)
        return [(weight * w2, (action,), s2) for w2, s2 in apply(state, action, rules)]

    # No item fired: shoot. Use the intent already committed by an earlier
    # handsaw branch if there is one; otherwise derive it fresh.
    dist: tuple[tuple[float, Player], ...]
    if committed_target is not None:
        dist = ((1.0, committed_target),)
    else:
        dist = _shot_distribution(view, rules)

    branches = []
    for w, target in dist:
        if target is Player.PLAYER:
            action = Action(ActionKind.SHOOT_OPPONENT)
        else:
            action = Action(ActionKind.SHOOT_SELF)
        for w2, s2 in apply(state, action, rules):
            branches.append((weight * w * w2, (action,), s2))
    return branches


def _merge(branches: list[DealerBranch]) -> tuple[DealerBranch, ...]:
    """Sum the weights of branches that agree on both actions and successor.

    Two chance outcomes can land on the same `GameState` — canonicalization
    (SPEC.md §5.3) makes that more common than it looks. Collapsing them keeps
    M4's search from walking an identical subtree twice and keeps a
    distribution small enough for a human to check by hand.

    Keyed on `(actions, state)` rather than the state alone: distinct lines
    that happen to converge stay distinct, because the TUI renders the actions
    and merging them away would lose which line was taken. Order is
    first-appearance, so the result stays deterministic.
    """
    merged: dict[tuple[tuple[Action, ...], GameState], float] = {}
    for weight, actions, successor in branches:
        key = (actions, successor)
        merged[key] = merged.get(key, 0.0) + weight
    return tuple((w, a, s) for (a, s), w in merged.items())


# ---------------------------------------------------------------------------
# dealer_step — public entry point
# ---------------------------------------------------------------------------


def dealer_step(state: GameState, rules: Rules) -> tuple[DealerBranch, ...]:
    """The probability-weighted distribution over the Dealer's single next action.

    Weights sum to 1.0. Callers (M4's solver) loop this until the turn passes
    — every `Action` here retains or ends the turn exactly as
    `buckshotcalc.engine.actions.apply` says it does, since that is the only
    place transitions are computed.

    Lazy branching (docs/dealer-knowledge.md): if the Dealer resolved slot 0
    itself (`0 in state.dealer_knows`) but we have not, the policy is about to
    consult a value we lack. Branch there, and only there, as a chance node
    weighted by our belief (`chamber.p_live()`), resolving slot 0 for us too
    inside each branch — sound because every Dealer behaviour whose condition
    depends on that value discloses it through the resulting observation (see
    the note's table). Elsewhere, `dealer_view` alone determines the Dealer's
    behaviour; our own resolved/unresolved slots never do.
    """
    if state.turn is not Player.DEALER:
        raise ValueError("dealer_step: state.turn is not Player.DEALER")
    if state.chamber.is_empty:
        raise ValueError("dealer_step: chamber is empty; caller must handle reload (SPEC.md §7.4)")

    if 0 in state.dealer_knows and state.chamber.slots[0] is None:
        chamber = state.chamber
        p_live = chamber.p_live()
        branches: list[DealerBranch] = []
        if p_live < 1.0:
            blank_state = state.with_chamber(chamber.resolve(0, Shell.BLANK))
            branches.extend(
                (w * (1.0 - p_live), a, s) for w, a, s in dealer_step(blank_state, rules)
            )
        if p_live > 0.0:
            live_state = state.with_chamber(chamber.resolve(0, Shell.LIVE))
            branches.extend((w * p_live, a, s) for w, a, s in dealer_step(live_state, rules))
        return _merge(branches)

    view = dealer_view(state, rules)
    return _merge(_evaluate_from(state, view, rules, 0, 1.0, None))


def dealer_item_cap_reached(state: GameState, rules: Rules) -> bool:
    """Whether the Dealer's turn has hit `rules.solver.max_items_per_turn` (SPEC.md §7.5).

    `dealer_step` already respects the cap (via `legal_actions`, the same
    gate the player is held to); this is exposed only so M4/the TUI can
    render the "search cap reached" warning SPEC.md §7.5 and §8 require.
    """
    return item_cap_reached(state, rules)
