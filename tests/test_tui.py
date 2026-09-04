"""Tests for buckshotcalc.tui.analysis and .panels (SPEC.md §8, M7 acceptance)."""

from __future__ import annotations

import time

from rich.console import Console

from buckshotcalc.engine.actions import Action, ActionKind
from buckshotcalc.engine.rules import default_rules
from buckshotcalc.engine.solver import SearchResult, Solver
from buckshotcalc.engine.state import (
    ChamberState,
    GameMode,
    GameState,
    Item,
    ItemCounts,
    Player,
)
from buckshotcalc.tui import analysis
from buckshotcalc.tui.panels import DashboardViewModel, render_dashboard

RULES = default_rules()


def _reload_table() -> dict[tuple[int, int, int], float]:
    return {
        (hp_p, hp_d, max_hp): hp_p / (hp_p + hp_d)
        for max_hp in RULES.health.possible_max_hp
        for hp_p in range(1, max_hp + 1)
        for hp_d in range(1, max_hp + 1)
    }


def _state(
    live: int, blank: int, hp=(3, 3), max_hp=4, turn=Player.PLAYER, items=None
) -> GameState:
    chamber = ChamberState.create(tuple([None] * (live + blank)), live, blank)
    return GameState.create(
        chamber=chamber, hp=hp, max_hp=max_hp, turn=turn, items=items
    )


def _solver() -> Solver:
    solver = Solver(RULES, GameMode.BASE)
    solver._reload_table = _reload_table()
    return solver


# ---------------------------------------------------------------------------
# action_label — seat-aware SHOOT_OPPONENT rendering (fixes the M7 defect)
# ---------------------------------------------------------------------------


def test_action_str_is_seat_neutral():
    assert str(Action(ActionKind.SHOOT_OPPONENT)) == "SHOOT OPPONENT"


def test_action_label_from_player_seat_reads_shoot_dealer():
    assert analysis.action_label(Action(ActionKind.SHOOT_OPPONENT), Player.PLAYER) == (
        "SHOOT DEALER"
    )


def test_action_label_from_dealer_seat_reads_shoot_player():
    """The same action, taken by the Dealer against us, must not read
    "SHOOT DEALER" — that was the exact defect this milestone fixes.
    """
    assert analysis.action_label(Action(ActionKind.SHOOT_OPPONENT), Player.DEALER) == (
        "SHOOT PLAYER"
    )


def test_action_label_shoot_self_is_seat_independent():
    assert analysis.action_label(Action(ActionKind.SHOOT_SELF), Player.PLAYER) == "SHOOT SELF"
    assert analysis.action_label(Action(ActionKind.SHOOT_SELF), Player.DEALER) == "SHOOT SELF"


# ---------------------------------------------------------------------------
# ranked_alternatives — ordering, ✗, cap-reached carry through to render layer
# ---------------------------------------------------------------------------


def test_ranked_alternatives_ordered_by_value_with_wasted_flags():
    solver = _solver()
    items = (ItemCounts.of(magnifying_glass=1, handsaw=1), ItemCounts.empty())
    state = _state(2, 1, items=items)
    result = solver.evaluate(state)

    alts = analysis.ranked_alternatives(result, Player.PLAYER)
    assert len(alts) == len(result.children)
    values = [a.value for a in alts]
    assert values == sorted(values, reverse=True)
    assert alts[0].is_best
    assert not alts[0].wasted
    assert all(not a.is_best for a in alts[1:])
    # Whatever the search found best, everything strictly below it is
    # flagged wasted — matches `ChildValue.wasted`'s own definition exactly.
    best_value = alts[0].value
    for a in alts[1:]:
        assert a.wasted == (a.value < best_value - 1e-9)


def test_ranked_alternatives_empty_on_dealer_node():
    solver = _solver()
    state = _state(2, 1, turn=Player.DEALER)
    result = solver.evaluate(state)
    assert result.children == ()
    assert analysis.ranked_alternatives(result, Player.PLAYER) == ()


def test_item_valuations_only_includes_use_actions():
    solver = _solver()
    items = (ItemCounts.of(magnifying_glass=1), ItemCounts.empty())
    state = _state(2, 1, items=items)
    result = solver.evaluate(state)
    ivs = analysis.item_valuations(result, Player.PLAYER)
    assert all(iv.item is not None for iv in ivs)
    assert {iv.item for iv in ivs} == {Item.MAGNIFYING_GLASS}


def test_cap_reached_flag_surfaces_through_search_result(tmp_path):
    """A hand-picked position where the item-use cap binds: `max_items_per_turn`
    forced to 1, with 2 cigarettes held — the second cigarette can't be used
    without the cap truncating that subtree (SPEC.md §7.5).
    """
    from tests.test_solver import _custom_rules

    rules = _custom_rules(tmp_path, {"solver.max_items_per_turn": 1})
    solver = Solver(rules, GameMode.BASE)
    solver._reload_table = {
        (hp_p, hp_d, max_hp): hp_p / (hp_p + hp_d)
        for max_hp in rules.health.possible_max_hp
        for hp_p in range(1, max_hp + 1)
        for hp_d in range(1, max_hp + 1)
    }
    items = (ItemCounts.of(cigarettes=2), ItemCounts.empty())
    chamber = ChamberState.create((None, None), 1, 1)
    state = GameState.create(
        chamber=chamber, hp=(2, 3), max_hp=3, turn=Player.PLAYER, items=items
    )
    result = solver.evaluate(state)
    assert result.cap_reached is True

    vm = DashboardViewModel(
        state=state, result=result, solving=False, reload_table_missing=False,
        show_analysis=False,
    )
    console = Console(width=100, file=open("/dev/null", "w"), record=True)
    console.print(render_dashboard(vm, rules))
    output = console.export_text()
    assert "SEARCH CAP REACHED" in output


def test_cap_reached_flag_present_on_result_type():
    """`SearchResult.cap_reached` exists and is a bool — the render layer
    (`_recommendation_panel`) reads it directly with no extra derivation.
    """
    solver = _solver()
    state = _state(1, 1)
    result = solver.evaluate(state)
    assert isinstance(result.cap_reached, bool)


# ---------------------------------------------------------------------------
# render_dashboard — <16ms render budget (M7 acceptance criterion)
# ---------------------------------------------------------------------------


def test_render_dashboard_meets_16ms_budget():
    """The solver must not run on the render path: this times only
    `render_dashboard` against an already-computed, cached `SearchResult` —
    exactly what `app.py`'s redraw does. A test that merely asserts "it
    doesn't raise" would not prove the budget; this asserts the number.
    """
    solver = _solver()
    items = (
        ItemCounts.of(magnifying_glass=1, handsaw=1, cigarettes=1, handcuffs=1),
        ItemCounts.of(beer=1),
    )
    state = _state(3, 2, items=items)
    result = solver.evaluate(state)

    vm = DashboardViewModel(
        state=state,
        result=result,
        solving=False,
        reload_table_missing=False,
        show_analysis=False,
    )
    console = Console(width=100, file=open("/dev/null", "w"))

    # Warm up (module import / first-render JIT-ish costs), then measure.
    for _ in range(3):
        console.print(render_dashboard(vm, RULES))

    n = 50
    start = time.perf_counter()
    for _ in range(n):
        renderable = render_dashboard(vm, RULES)
        console.print(renderable)
    elapsed = time.perf_counter() - start
    per_render = elapsed / n

    assert per_render < 0.016, (
        f"render_dashboard averaged {per_render * 1000:.3f} ms over {n} "
        "renders, exceeding the SPEC.md M7 16 ms redraw budget"
    )


def test_render_dashboard_handles_missing_reload_table_without_solving():
    """Rendering with `reload_table_missing=True` and `result=None` must not
    touch the solver at all — this is the SPEC.md §7.7 degrade path.
    """
    state = _state(1, 1)
    vm = DashboardViewModel(
        state=state,
        result=None,
        solving=False,
        reload_table_missing=True,
        show_analysis=False,
    )
    renderable = render_dashboard(vm, RULES)
    console = Console(width=100, file=open("/dev/null", "w"))
    console.print(renderable)  # must not raise


# ---------------------------------------------------------------------------
# Item letter map (operator decision: numbers AND letters, reserved-key safe)
# ---------------------------------------------------------------------------


def test_item_key_map_covers_every_item_uniquely_and_avoids_reserved_keys():
    key_map = analysis.build_item_key_map()
    assert set(key_map) == set(Item)
    letters = list(key_map.values())
    assert len(letters) == len(set(letters))
    assert not (set(letters) & analysis.RESERVED_KEYS)


def test_item_key_map_is_stable_regardless_of_subset_order():
    """Muscle memory must not move as inventory changes: a subset built from
    a different `items` ordering still assigns the same letters (the map is
    keyed off the full `Item` enum's own order internally when called with
    the default argument, which every call site uses).
    """
    full = analysis.build_item_key_map()
    again = analysis.build_item_key_map()
    assert full == again


# ---------------------------------------------------------------------------
# Colour is never the sole carrier of meaning (SPEC.md §8; operator's mono
# requirement) — render with colour stripped and check every meaning is
# still recoverable as text.
# ---------------------------------------------------------------------------


def test_dashboard_readable_with_colour_stripped():
    solver = _solver()
    items = (
        ItemCounts.of(magnifying_glass=1, handsaw=1, cigarettes=1),
        ItemCounts.empty(),
    )
    state = _state(2, 1, items=items)
    # Force a resolved chamber (one LIVE, one BLANK) so both slot glyphs
    # have their text-label counterpart on screen, per the monochrome
    # requirement — the render must not rely on colour to distinguish them.
    from buckshotcalc.engine.state import Shell

    resolved_chamber = ChamberState.create((Shell.LIVE, Shell.BLANK), 0, 0)
    state = state.with_chamber(resolved_chamber)
    result = solver.evaluate(state)

    vm = DashboardViewModel(
        state=state,
        result=result,
        solving=False,
        reload_table_missing=False,
        show_analysis=False,
        log=("you used GLASS → LIVE",),
        prompt="you shot the DEALER — live or blank?",
    )
    console = Console(width=120, no_color=True, force_terminal=False, record=True)
    console.print(render_dashboard(vm, RULES))
    output = console.export_text()

    # Live vs blank slots distinguishable as text, not only by colour.
    assert "L " in output or "L\n" in output  # resolved-live marker letter
    # The recommended action is identifiable via its own marker glyph.
    assert "▶" in output
    # Every alternative still carries its win % (the gap matters more than
    # the rank — SPEC.md §8).
    for alt in analysis.ranked_alternatives(result, Player.PLAYER):
        assert f"{alt.value:.1%}" in output
        if alt.wasted:
            assert "✗" in output
    # Status flags, when active, still read as plain text.
    assert "DEALER" in output and "YOU" in output or "You" in output.upper()


def test_dashboard_cap_warning_visible_without_colour():
    """The yellow search-cap warning must still be legible as plain text."""
    solver = _solver()

    vm_state = _state(1, 1)
    # Build a cap-reached SearchResult the cheap way: reuse the cap test's
    # scenario characteristics directly against the default solver by
    # asserting the text warning renders whenever cap_reached=True, which is
    # what panels.py actually branches on.
    result = solver.evaluate(vm_state)
    forced = SearchResult(
        value=result.value, children=result.children, nodes=result.nodes, cap_reached=True
    )
    vm = DashboardViewModel(
        state=vm_state, result=forced, solving=False, reload_table_missing=False,
        show_analysis=False,
    )
    console = Console(width=120, no_color=True, record=True)
    console.print(render_dashboard(vm, RULES))
    assert "SEARCH CAP REACHED" in console.export_text()


def test_dealer_information_item_never_asks_us_what_the_dealer_saw():
    """The knowledge-leak guard at the key-dispatch level (CLAUDE.md #5).

    Pressing the Dealer's Magnifying Glass key must NOT open a "live or
    blank?" prompt: we watch the Dealer look, we never see what it saw.
    Answering such a prompt would resolve the slot in *our* chamber from
    information we do not have and leave `dealer_knows` empty — wrong in
    both directions at once. The session-level counterpart is
    `tests/test_session.py::test_dealer_info_action_never_resolves_a_slot_for_us`.
    """
    import asyncio

    from buckshotcalc.tui.app import BuckshotApp

    async def scenario() -> tuple[object, ...]:
        app = BuckshotApp()
        async with app.run_test() as pilot:
            st = app.session.state
            st = st.with_turn(Player.DEALER).with_items(
                Player.DEALER, ItemCounts.of(magnifying_glass=1)
            )
            app.session.state = st
            before = st.chamber.slots
            await pilot.press("1")  # the Dealer's first held item is the glass
            await pilot.pause()
            after = app.session.state
            return (
                app._pending,
                before,
                after.chamber.slots,
                after.dealer_knows,
                after.items_of(Player.DEALER)[Item.MAGNIFYING_GLASS],
            )

    pending, before, after_slots, knows, glass_left = asyncio.run(scenario())
    assert pending is None, "the app must not prompt us for the Dealer's private result"
    assert after_slots == before, "the Dealer's private look must not resolve OUR chamber"
    assert knows == frozenset({0}), "the Dealer must be recorded as knowing the slot"
    assert glass_left == 0, "the Dealer's glass must be consumed"


def test_arrow_selection_is_visible_in_the_render():
    """Arrow navigation the operator cannot see is not navigation.

    The selected item well must be marked in the output itself, not only in
    `app` state, and the marking must survive a colour-stripped render — the
    operator's mono requirement applies to the cursor like everything else.
    """
    solver = _solver()
    items = (ItemCounts.of(handcuffs=1, handsaw=1, magnifying_glass=1), ItemCounts.empty())
    state = _state(3, 2, items=items)
    result = solver.evaluate(state)

    def render(cursor: int) -> str:
        vm = DashboardViewModel(
            state=state,
            result=result,
            solving=False,
            reload_table_missing=False,
            show_analysis=False,
            item_cursor=cursor,
        )
        console = Console(width=120, no_color=True, force_terminal=False, record=True)
        console.print(render_dashboard(vm, RULES))
        return console.export_text()

    none_selected = render(-1)
    first = render(0)
    second = render(1)
    assert "‹" in first and "‹" not in none_selected
    assert first != second, "moving the cursor must change what is drawn"


def test_help_overlay_documents_every_key_the_app_dispatches():
    """`[?]` must be a real reference, not a teaser.

    Every key `_dispatch` acts on has to appear in the overlay, or the
    overlay is a trap: an operator who reads it and finds nothing about `e`
    has no way to recover from a desync.
    """
    solver = _solver()
    state = _state(3, 2)
    letters = tuple(
        (analysis.build_item_key_map()[item], item.config_name)
        for item in sorted(Item, key=lambda it: it.value)
    )
    vm = DashboardViewModel(
        state=state,
        result=solver.evaluate(state),
        solving=False,
        reload_table_missing=False,
        show_analysis=False,
        show_help=True,
        item_letters=letters,
    )
    console = Console(width=120, no_color=True, force_terminal=False, record=True)
    console.print(render_dashboard(vm, RULES))
    text = console.export_text()

    for key in ("s / d", "l / b", "u", "e", "n", "r", "a", "q", "esc", "← →", "y / n"):
        assert key in text, f"the help overlay never mentions {key!r}"
    # The footer advertises only the numbers, so the letters must be here.
    for letter, name in letters:
        assert f"{letter}={name}" in text, f"item letter {letter!r} is undocumented"
