"""Memoized expectimax solver and reload value table (SPEC.md §7).

Pure stdlib. `Solver` is the M4 deliverable: given a loaded `Rules` and a
`GameMode` (which item list a reload draw comes from), it answers
`P(player wins the current round)` for any reachable `GameState`, plus a
ranked breakdown of the root's legal actions for the TUI.

Termination argument (required by the milestone brief, not merely assumed):
every transition in `actions.apply` and `dealer.dealer_step` strictly
decreases the lexicographic measure `(len(state.chamber.slots), total items
held by both sides)`.

- A shot (self or opponent) always pops a shell: `len(chamber.slots)`
  decreases, so the measure decreases regardless of what happens to items.
- Every item use consumes one item from the mover's rack (`_apply_use`
  decrements the held count before dispatching), so `len(chamber.slots)` is
  unchanged but total items strictly decreases. Adrenaline both consumes
  itself and, on the stolen item's own `_apply_use`, consumes that item too
  — a net decrease of (at least) one, never an increase, and it can never
  create a state where the *combined* rack is larger than before the steal
  (a transfer changes who holds an item, not how many exist, and the use
  immediately following the transfer removes it again).
- A blank self-shot pops a shell (chamber measure drops) and refills the
  item-use *budget* (`items_used_this_turn` resets to 0 via
  `_new_turn_same_mover`) but does not add any items to either rack, so the
  second component of the measure is untouched by the reset — only the
  first component (which strictly decreased) matters for that step.
- Dealer decision nodes are themselves resolved by finitely many applications
  of `apply` chained by `_evaluate_from` (at most `len(item_priority)` items
  plus one shot), each of which is one of the above cases.

So every root-to-leaf path through `_expectimax` (excluding the reload
boundary, which is a distinct, separately-terminating fixed point — see
`_compute_reload_table`) strictly decreases a measure bounded below by
`(0, 0)`, hence terminates. Reaching `(0, *)` is exactly the
`state.chamber.is_empty` check, which routes to `reload_value` rather than
recursing further within the same load.
"""

from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass
from pathlib import Path

from buckshotcalc.engine.actions import (
    Action,
    apply,
    item_cap_reached,
    legal_actions,
)
from buckshotcalc.engine.dealer import dealer_step
from buckshotcalc.engine.rules import Rules, ShellsConfig
from buckshotcalc.engine.state import (
    ChamberState,
    GameMode,
    GameState,
    Item,
    ItemCounts,
    Player,
)

# A reload-value lookup: (hp_player, hp_dealer, max_hp) -> P(player wins).
ReloadFn = "callable[[int, int, int], float]"

_WASTE_EPSILON = 1e-12  # SPEC.md §8's `✗` marker — see ChildValue.wasted docstring.


# ---------------------------------------------------------------------------
# Public result types (pinned API — see the M4 brief)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChildValue:
    """One root-level action and its value, for the TUI's ranked display (SPEC.md §8)."""

    action: Action
    value: float
    # `wasted` means STRICTLY worse than the best available action at this
    # node: `value < best_value - _WASTE_EPSILON`. This is a chosen
    # definition, not a semantic read of "this item's answer cannot change
    # the decision" — the milestone brief is explicit that the value gap
    # already expresses that, and inferring intent on top of it would be a
    # guess. An information item whose answer truly cannot move the needle
    # ties the best line's value (within epsilon) and is therefore NOT
    # flagged, which is correct: spending it isn't wrong, it just isn't
    # necessary either.
    wasted: bool


@dataclass(frozen=True, slots=True)
class SearchResult:
    """The result of `Solver.evaluate` (SPEC.md §7.1, §8)."""

    value: float
    children: tuple[ChildValue, ...]  # descending by value; empty at a dealer/terminal node
    nodes: int  # nodes evaluated for this call (memo hits do not count)
    cap_reached: bool  # SPEC.md §7.5 — the item cap bound somewhere in this subtree


# ---------------------------------------------------------------------------
# Shell configuration enumeration (SPEC.md §3.1 step 3, §7.4 step 2)
# ---------------------------------------------------------------------------


def _shell_configs(shells: ShellsConfig) -> tuple[tuple[float, int, int], ...]:
    """`(weight, live, blank)` triples for every legal load, weights summing to 1.0.

    Uniform over totals in `[min_total, max_total]` (SPEC.md §3.1 step 3). An
    even total splits equally; an odd total has exactly one extra of one
    type, with the two variants (extra-live, extra-blank) splitting that
    total's weight evenly. Nothing here is a literal `2`, `8`, or a
    hardcoded split rule — every bound comes from `shells`.

    `shells.even_total_splits_equally` and `shells.odd_total_differs_by_one`
    are read and asserted true: SPEC.md and `rules.toml` document no
    alternative split algorithm, so a rules file that sets either to `False`
    has no implementation to fall back to. This is a judgment call — see the
    milestone report.
    """
    if not shells.even_total_splits_equally or not shells.odd_total_differs_by_one:
        raise NotImplementedError(
            "reload_value: shells.even_total_splits_equally and "
            "shells.odd_total_differs_by_one must both be true — SPEC.md §3.1 "
            "defines no alternative split rule for either being false"
        )

    totals = range(shells.min_total, shells.max_total + 1)
    totals = list(totals)
    if not totals:
        raise ValueError("shells: no legal total in [min_total, max_total]")
    w_total = 1.0 / len(totals)

    configs: list[tuple[float, int, int]] = []
    for total in totals:
        if total % 2 == 0:
            half = total // 2
            configs.append((w_total, half, half))
        else:
            base = total // 2
            configs.append((w_total / 2.0, base + 1, base))
            configs.append((w_total / 2.0, base, base + 1))

    for _, live, blank in configs:
        assert live >= shells.min_live and blank >= shells.min_blank, (
            "reload_value: a generated shell split violates rules.shells minimums "
            f"(live={live}, blank={blank}, min_live={shells.min_live}, "
            f"min_blank={shells.min_blank})"
        )
    return tuple(configs)


def _draw_items(rng: random.Random, rules: Rules, item_list: tuple[Item, ...]) -> ItemCounts:
    """One side's item draw for a reload sample (SPEC.md §7.4 step 3).

    Count drawn uniformly from `[dealt_per_round_min, dealt_per_round_max]`;
    each item drawn uniformly (with replacement) from `item_list`. The draw
    count is cross-validated (`rules.py`) to never exceed `items.max_slots`,
    so no separate cap is applied here.
    """
    k = rng.randint(rules.items.dealt_per_round_min, rules.items.dealt_per_round_max)
    counts = [0] * len(Item)
    for _ in range(k):
        item = item_list[rng.randrange(len(item_list))]
        counts[item.value] += 1
    return ItemCounts(tuple(counts))


def _cap_truncated(state: GameState, rules: Rules) -> bool:
    """Whether `rules.solver.max_items_per_turn` cut off a real choice at `state` (SPEC.md §7.5).

    True iff the item-use cap has been reached AND at least one item action
    would otherwise have been legal. Checked by probing `legal_actions` on a
    copy of `state` with `items_used_this_turn` reset to 0 — a plain field
    reset via the public `with_items_used_this_turn`, not a reimplemented
    transition — and asking whether that probe offers anything beyond the
    two shot actions every player node always has.
    """
    if not item_cap_reached(state, rules):
        return False
    probe = state.with_items_used_this_turn(0)
    return len(legal_actions(probe, rules)) > 2


# ---------------------------------------------------------------------------
# Disk cache (SPEC.md §7.4)
# ---------------------------------------------------------------------------


def _cache_dir() -> Path:
    """`$XDG_CACHE_HOME/buckshotcalc/`, falling back to `~/.cache/buckshotcalc/`."""
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "buckshotcalc"


def _cache_path(rules: Rules, mode: GameMode) -> Path:
    return _cache_dir() / f"reload_{mode.name.lower()}_{rules.fingerprint}.json"


def _read_cache(rules: Rules, mode: GameMode) -> dict[tuple[int, int, int], float] | None:
    """Read a cached reload table, or `None` on any miss/mismatch/corruption.

    Never raises: a missing file, unreadable bytes, malformed JSON, or a
    fingerprint/mode mismatch are all treated as "recompute", per the
    milestone brief ("a cache file whose fingerprint does not match is
    ignored, not repaired"; "corrupt/unreadable cache must degrade to
    recomputation, never raise"). Only the read path is guarded — a write
    failure is allowed to raise, since silently losing a cache write is not
    a correctness concern the way trusting a bad read is.
    """
    if not rules.solver.reload_table_cache:
        return None
    path = _cache_path(rules, mode)
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    if raw.get("fingerprint") != rules.fingerprint or raw.get("mode") != int(mode):
        return None
    try:
        table_raw = raw["table"]
        table: dict[tuple[int, int, int], float] = {}
        for k, v in table_raw.items():
            hp_p_s, hp_d_s, max_hp_s = k.split(",")
            table[(int(hp_p_s), int(hp_d_s), int(max_hp_s))] = float(v)
    except (KeyError, ValueError, AttributeError, TypeError):
        return None
    return table


def _write_cache(
    rules: Rules, mode: GameMode, table: dict[tuple[int, int, int], float]
) -> None:
    """Write the reload table to disk, gated on `rules.solver.reload_table_cache`."""
    if not rules.solver.reload_table_cache:
        return
    path = _cache_path(rules, mode)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "fingerprint": rules.fingerprint,
        "mode": int(mode),
        "table": {f"{k[0]},{k[1]},{k[2]}": v for k, v in table.items()},
    }
    path.write_text(json.dumps(payload))


# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------


class Solver:
    """Memoized expectimax over `GameState`, plus the reload value table (SPEC.md §7).

    One instance is valid for exactly one `(rules, mode)` pair: the memo and
    the reload table both hang off that pair's lifetime, which is why this
    is a class rather than the module-level `@lru_cache` SPEC.md §7.1
    sketches — that sketch is illustrative, this instance is the
    implementation.
    """

    def __init__(self, rules: Rules, mode: GameMode) -> None:
        self.rules = rules
        self.mode = mode
        # Memoizes (value, cap_reached) together, not value alone — SPEC.md
        # §7.5's warning must propagate through the memo or a truncated
        # subtree silently looks exact to every node above it.
        self._memo: dict[GameState, tuple[float, bool]] = {}
        self._nodes = 0
        # Built lazily, once, on first need (`_ensure_reload_table`) — never
        # recomputed for the lifetime of this instance. `value()` only ever
        # reads the finished table via `reload_value`; the fixed-point sweep
        # itself never calls back into `value()`/`_expectimax` with this
        # table as the reload source (see `_compute_reload_table`), so there
        # is no reentrancy: the table-building recursion always reads from a
        # frozen per-sweep snapshot, not from `self`.
        self._reload_table: dict[tuple[int, int, int], float] | None = None

    # -- public API -----------------------------------------------------

    def value(self, state: GameState) -> float:
        """`P(player wins the round)` from `state` (SPEC.md §7.1)."""
        return self._expectimax(state, self._memo, self.reload_value, count_nodes=True)[0]

    def evaluate(self, state: GameState) -> SearchResult:
        """`value(state)` plus the root's ranked children (SPEC.md §7.1, §8).

        `children` is populated only at a live player decision node — empty
        at a terminal state, a reload boundary, or a Dealer node, per the
        pinned `SearchResult.children` contract.
        """
        state = state.canonical()
        nodes_before = self._nodes
        val, cap = self._expectimax(state, self._memo, self.reload_value, count_nodes=True)

        children: tuple[ChildValue, ...] = ()
        if state.winner() is None and not state.chamber.is_empty and state.turn is Player.PLAYER:
            actions = legal_actions(state, self.rules)
            assert actions, "player node with no legal actions (a shot is always available)"
            scored: list[tuple[Action, float]] = []
            for action in actions:
                v = 0.0
                for weight, successor in apply(state, action, self.rules):
                    cv, _ = self._expectimax(
                        successor, self._memo, self.reload_value, count_nodes=True
                    )
                    v += weight * cv
                scored.append((action, v))
            best_value = max(v for _, v in scored)
            # Stable sort: ties keep `legal_actions`'s original order, per
            # the milestone brief's determinism requirement.
            ranked = sorted(scored, key=lambda pair: pair[1], reverse=True)
            children = tuple(
                ChildValue(action=a, value=v, wasted=v < best_value - _WASTE_EPSILON)
                for a, v in ranked
            )

        nodes = self._nodes - nodes_before
        return SearchResult(value=val, children=children, nodes=nodes, cap_reached=cap)

    def has_cached_reload_table(self) -> bool:
        """Whether a valid reload table is already available, without building one.

        Purely additive query used by the TUI (SPEC.md §7.7, M7 brief): the
        real `rules.toml`-scale sweep takes on the order of 19 minutes and
        has never completed (docs/decisions-pending.md items 1-3), so the
        TUI must check this *before* calling `evaluate`/`value` on a
        position that might reach a reload boundary — never trigger the
        build from a render/event path. Returns `True` if the in-memory
        table is already built, or if a fingerprint-matching cache file is
        on disk; `False` otherwise. Never builds or writes anything itself.
        """
        if self._reload_table is not None:
            return True
        return _read_cache(self.rules, self.mode) is not None

    def reload_value(self, hp_player: int, hp_dealer: int, max_hp: int) -> float:
        """`P(player wins)` from a fresh, unresolved load at this health (SPEC.md §7.4).

        Lazily builds the fixed-point table on first call, then reads it.
        `(hp_player, hp_dealer, max_hp)` outside the table (hp not in
        `1..max_hp`, or `max_hp` not in `rules.health.possible_max_hp`)
        should never be reachable from a well-formed `GameState` — the
        terminal HP checks in `_expectimax` run before any reload lookup, so
        both HPs are always >= 1 by the time this is called, and `max_hp` is
        fixed for a round and only ever set from
        `rules.health.possible_max_hp`. If it happens anyway, this raises
        `KeyError` rather than silently returning a heuristic value.
        """
        self._ensure_reload_table()
        assert self._reload_table is not None
        key = (hp_player, hp_dealer, max_hp)
        if key not in self._reload_table:
            raise KeyError(
                f"reload_value: {key} is outside the reload table — this indicates "
                "a GameState reached a reload boundary with HP or max_hp the table "
                "was never built for; see Solver.reload_value's docstring"
            )
        return self._reload_table[key]

    # -- core recursion ---------------------------------------------------

    def _expectimax(
        self,
        state: GameState,
        memo: dict[GameState, tuple[float, bool]],
        reload_fn,
        count_nodes: bool,
    ) -> tuple[float, bool]:
        """`(value, cap_reached)` at `state`, memoized in `memo` (SPEC.md §7.1).

        Shared by the live search (`memo=self._memo`, `reload_fn=self.reload_value`)
        and the reload fixed-point's inner solves (a fresh scratch `memo` per
        sweep, `reload_fn` reading that sweep's frozen `V` snapshot) — the two
        differ only in where a reload boundary's value comes from, never in
        the recursion itself.

        Terminal order (pinned): Dealer HP <= 0, then player HP <= 0, then
        empty chamber. A player node with no legal actions cannot happen (a
        shot is always available), and is asserted rather than silently
        returning 0.0.
        """
        state = state.canonical()
        cached = memo.get(state)
        if cached is not None:
            return cached

        if count_nodes:
            self._nodes += 1

        winner = state.winner()
        if winner is Player.PLAYER:
            result = (1.0, False)
        elif winner is Player.DEALER:
            result = (0.0, False)
        elif state.chamber.is_empty:
            result = (reload_fn(state.hp[0], state.hp[1], state.max_hp), False)
        elif state.turn is Player.PLAYER:
            result = self._player_node(state, memo, reload_fn, count_nodes)
        else:
            result = self._dealer_node(state, memo, reload_fn, count_nodes)

        memo[state] = result
        return result

    def _player_node(
        self,
        state: GameState,
        memo: dict[GameState, tuple[float, bool]],
        reload_fn,
        count_nodes: bool,
    ) -> tuple[float, bool]:
        """`max` over `legal_actions` (SPEC.md §7.1)."""
        actions = legal_actions(state, self.rules)
        assert actions, "player node with no legal actions (a shot is always available)"
        best_value: float | None = None
        any_cap = False
        for action in actions:
            v = 0.0
            for weight, successor in apply(state, action, self.rules):
                cv, ccap = self._expectimax(successor, memo, reload_fn, count_nodes)
                v += weight * cv
                any_cap = any_cap or ccap
            if best_value is None or v > best_value:
                best_value = v
        assert best_value is not None
        return (best_value, any_cap or _cap_truncated(state, self.rules))

    def _dealer_node(
        self,
        state: GameState,
        memo: dict[GameState, tuple[float, bool]],
        reload_fn,
        count_nodes: bool,
    ) -> tuple[float, bool]:
        """Policy-weighted average over `dealer_step` — NOT a min node (SPEC.md §7.2)."""
        branches = dealer_step(state, self.rules)
        total = 0.0
        any_cap = False
        for weight, _actions, successor in branches:
            cv, ccap = self._expectimax(successor, memo, reload_fn, count_nodes)
            total += weight * cv
            any_cap = any_cap or ccap
        return (total, any_cap or _cap_truncated(state, self.rules))

    # -- reload fixed point (SPEC.md §7.4) ---------------------------------

    def _ensure_reload_table(self) -> None:
        if self._reload_table is None:
            self._reload_table = self._compute_reload_table()

    def _item_list(self) -> tuple[Item, ...]:
        items = self.rules.items.base_items
        if self.mode is GameMode.DOUBLE_OR_NOTHING:
            items = items + self.rules.items.double_or_nothing_items
        return items

    def _draw_samples(
        self,
        hp_player: int,
        hp_dealer: int,
        max_hp: int,
        configs: tuple[tuple[float, int, int], ...],
    ) -> list[list[tuple[ItemCounts, ItemCounts]]]:
        """Deterministic item-draw samples for one table entry, one list per config.

        Seeded from `rules.fingerprint` plus the entry key (SPEC.md §7.4 step
        3's determinism requirement) — NOT from the config or the sweep
        iteration, so the same finite sample set is reused across every
        sweep (stability: resampling every iteration would make the fixed
        point chase a moving target) and across configs (the two axes are
        independent in the real game, so sharing one draw stream across
        configs is not a correctness issue). `random.Random` with a string
        seed is documented to be stable across interpreter runs and
        platforms (it is not `hash()`-based), which is what "the same rules
        file always produces the same table" requires.
        """
        seed = f"{self.rules.fingerprint}:{int(self.mode)}:{hp_player}:{hp_dealer}:{max_hp}"
        rng = random.Random(seed)
        n = self.rules.solver.reload_item_draw_samples
        item_list = self._item_list()
        out: list[list[tuple[ItemCounts, ItemCounts]]] = []
        for _ in configs:
            draws = [
                (
                    _draw_items(rng, self.rules, item_list),
                    _draw_items(rng, self.rules, item_list),
                )
                for _ in range(n)
            ]
            out.append(draws)
        return out

    def _build_reload_state(
        self,
        hp_player: int,
        hp_dealer: int,
        max_hp: int,
        live: int,
        blank: int,
        items_player: ItemCounts,
        items_dealer: ItemCounts,
    ) -> GameState:
        """A fresh post-reload `GameState` (SPEC.md §7.4 step 4).

        `cuffed` is `(False, False)`, which is correct exactly when
        `rules.round.cuffs_clear_on_reload` is true. If it is false, a cuff
        can survive into the fresh load, and that is state the reload table's
        3-D key `(hp_player, hp_dealer, max_hp)` cannot carry — honoring it
        would need a fourth dimension the design deliberately does not have
        (SPEC.md §15.12). There is no approximation to fall back on that
        would not silently misprice every reload, so this raises rather than
        ignoring the flag, on the same principle as `_shell_configs`: a
        `rules.toml` key with no implementation behind it must fail loudly,
        never be read and discarded (CLAUDE.md non-negotiable #2).
        """
        if not self.rules.round_.cuffs_clear_on_reload:
            raise NotImplementedError(
                "reload_value: round.cuffs_clear_on_reload is false, but the "
                "reload table is keyed on health alone and cannot represent a "
                "cuff surviving into the next load — see SPEC.md §15.12"
            )
        chamber = ChamberState.create(tuple([None] * (live + blank)), live, blank)
        turn = (
            Player.PLAYER
            if self.rules.round_.player_moves_first_after_reload
            else Player.DEALER
        )
        return GameState.create(
            chamber=chamber,
            hp=(hp_player, hp_dealer),
            max_hp=max_hp,
            turn=turn,
            items=(items_player, items_dealer),
            sawed=False,
            cuffed=(False, False),
            dealer_knows=frozenset(),
            items_used_this_turn=0,
        )

    def _compute_reload_table(self) -> dict[tuple[int, int, int], float]:
        """Fixed-point solve of `V_reload` (SPEC.md §7.4).

        Jacobi-style iteration: every sweep reads a frozen snapshot of the
        previous sweep's `V` (never the in-progress `new_V`), so the result
        does not depend on the order table entries are visited in. The
        per-sweep search memo (`scratch_memo`) is rebuilt from scratch every
        sweep — reusing it across sweeps would memoize values computed under
        a stale `V`, which is exactly the poisoning the milestone brief warns
        about. That scratch memo is discarded once the sweep's `new_V` is
        collected; it never touches `self._memo`, which is reserved for the
        live search over the *finished* table.
        """
        cached = _read_cache(self.rules, self.mode)
        if cached is not None:
            return cached

        rules = self.rules
        keys = [
            (hp_p, hp_d, max_hp)
            for max_hp in rules.health.possible_max_hp
            for hp_p in range(1, max_hp + 1)
            for hp_d in range(1, max_hp + 1)
        ]
        configs = _shell_configs(rules.shells)
        samples = {key: self._draw_samples(*key, configs) for key in keys}

        v: dict[tuple[int, int, int], float] = {
            key: key[0] / (key[0] + key[1]) for key in keys
        }

        for _ in range(rules.solver.reload_max_iterations):
            snapshot = v  # frozen for this sweep; `new_v` never mutates it

            def reload_fn(hp_p: int, hp_d: int, mhp: int, _v=snapshot) -> float:
                return _v[(hp_p, hp_d, mhp)]

            scratch_memo: dict[GameState, tuple[float, bool]] = {}
            new_v: dict[tuple[int, int, int], float] = {}
            for key in keys:
                hp_p, hp_d, max_hp = key
                total = 0.0
                for (w_cfg, live, blank), draws in zip(configs, samples[key], strict=True):
                    s = 0.0
                    for items_p, items_d in draws:
                        state = self._build_reload_state(
                            hp_p, hp_d, max_hp, live, blank, items_p, items_d
                        )
                        val, _ = self._expectimax(
                            state, scratch_memo, reload_fn, count_nodes=False
                        )
                        s += val
                    total += w_cfg * (s / len(draws))
                new_v[key] = total

            delta = max(abs(new_v[k] - v[k]) for k in keys)
            v = new_v
            if delta < rules.solver.reload_fixedpoint_tolerance:
                break

        _write_cache(rules, self.mode, v)
        return v
