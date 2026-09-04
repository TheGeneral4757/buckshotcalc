"""Presentation-neutral derivation of what SPEC.md §8 displays.

Pure stdlib (CLAUDE.md, M7 brief) — turns a `SearchResult` and a `GameState`
into small, render-ready data. `panels.py` (textual/rich) consumes these
types; nothing here formats a colour or draws a box.
"""

from __future__ import annotations

from dataclasses import dataclass

from buckshotcalc.engine.actions import Action, ActionKind
from buckshotcalc.engine.solver import SearchResult
from buckshotcalc.engine.state import GameState, Item, Player, Shell


def action_label(action: Action, seat: Player) -> str:
    """Seat-aware label for `action`, taken by `seat` (SPEC.md §8's mock).

    `Action.__str__` is deliberately seat-neutral ("SHOOT OPPONENT") — a
    defect fixed in M7 (it used to hardcode "SHOOT DEALER" even for the
    Dealer's own action against us). This is where seat context is applied:
    the operator's own `SHOOT_OPPONENT` reads "SHOOT DEALER"; the same
    action taken from the Dealer's seat reads "SHOOT PLAYER".
    """
    if action.kind is ActionKind.SHOOT_OPPONENT:
        target = "DEALER" if seat is Player.PLAYER else "PLAYER"
        return f"SHOOT {target}"
    return str(action)


@dataclass(frozen=True, slots=True)
class RankedAlternative:
    """One root action, ready for the ranked-alternatives panel (SPEC.md §8)."""

    label: str
    value: float
    wasted: bool
    is_best: bool


def ranked_alternatives(
    result: SearchResult, seat: Player
) -> tuple[RankedAlternative, ...]:
    """`result.children` (already descending by value) as display rows.

    Empty when `result` carries no children — a terminal state, a reload
    boundary, or a Dealer-turn node (per `SearchResult.children`'s contract).
    """
    if not result.children:
        return ()
    return tuple(
        RankedAlternative(
            label=action_label(c.action, seat),
            value=c.value,
            wasted=c.wasted,
            is_best=(i == 0),
        )
        for i, c in enumerate(result.children)
    )


@dataclass(frozen=True, slots=True)
class ItemValuation:
    """One `USE`/Adrenaline-steal child, for the `[a]` analysis board's per-item table."""

    item: Item
    steal: Item | None
    label: str
    value: float
    wasted: bool


def item_valuations(result: SearchResult, seat: Player) -> tuple[ItemValuation, ...]:
    """The subset of `result.children` that are item uses, in `result`'s order."""
    out = []
    for c in result.children:
        if c.action.kind is ActionKind.USE:
            assert c.action.item is not None
            out.append(
                ItemValuation(
                    item=c.action.item,
                    steal=c.action.steal,
                    label=action_label(c.action, seat),
                    value=c.value,
                    wasted=c.wasted,
                )
            )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class SlotProbability:
    """One chamber slot's live-probability, for the `[a]` per-slot table."""

    index: int
    p_live: float
    resolved: Shell | None  # None iff still unresolved


def slot_probabilities(state: GameState) -> tuple[SlotProbability, ...]:
    """`P(live)` for every remaining chamber slot, resolved or not."""
    chamber = state.chamber
    total = chamber.unknown_live + chamber.unknown_blank
    pool_p_live = (chamber.unknown_live / total) if total else 0.0
    out = []
    for i, s in enumerate(chamber.slots):
        if s is not None:
            out.append(SlotProbability(index=i, p_live=float(s == Shell.LIVE), resolved=s))
        else:
            out.append(SlotProbability(index=i, p_live=pool_p_live, resolved=None))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class ChamberSummary:
    """P(live)/P(blank) for the chambered shell, plus the raw live/blank totals."""

    p_live: float
    total_live: int
    total_blank: int


def chamber_summary(state: GameState) -> ChamberSummary:
    chamber = state.chamber
    if chamber.is_empty:
        return ChamberSummary(p_live=0.0, total_live=0, total_blank=0)
    return ChamberSummary(
        p_live=chamber.p_live(),
        total_live=chamber.total_live(),
        total_blank=chamber.total_blank(),
    )


# ---------------------------------------------------------------------------
# Item letter map — operator decision: a fixed letter per item, in addition
# to the numbered "[1-N]" slot, so muscle memory doesn't move as inventory
# changes. Derived from each item's own `config_name` (engine-owned, not a
# `rules.toml` value), never a hardcoded per-item dict, and built once from
# the full `Item` enum so the mapping is stable across the whole session
# regardless of what is currently held.
# ---------------------------------------------------------------------------

#: Keys SPEC.md §9 and the M7 operator brief already assign elsewhere.
#: `y`/`n` are this build's documented extension for the Expired Medicine
#: outcome prompt (see `session.record_expired_medicine`, SPEC.md §15.15).
RESERVED_KEYS: frozenset[str] = frozenset("sdlbunreaqgpy")

_ALPHABET = "abcdefghijklmnopqrstuvwxyz"


def build_item_key_map(items: tuple[Item, ...] = tuple(Item)) -> dict[Item, str]:
    """A stable `Item -> single letter` map, dodging `RESERVED_KEYS`.

    Deterministic: iterates `items` in order (defaulting to full `Item` enum
    order), and for each tries the letters of its own `config_name` in
    order, falling back to the first unused letter of the alphabet. No two
    items ever share a letter.
    """
    taken: set[str] = set()
    out: dict[Item, str] = {}
    for item in items:
        letter = None
        for ch in item.config_name:
            if ch.isalpha() and ch not in RESERVED_KEYS and ch not in taken:
                letter = ch
                break
        if letter is None:
            for ch in _ALPHABET:
                if ch not in RESERVED_KEYS and ch not in taken:
                    letter = ch
                    break
        if letter is None:  # pragma: no cover - exhausted a-z, never happens with 10 items
            raise RuntimeError("build_item_key_map: exhausted available letters")
        taken.add(letter)
        out[item] = letter
    return out
