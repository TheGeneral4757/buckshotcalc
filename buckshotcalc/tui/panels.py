"""Renders the dashboard from cached data. Textual/rich only.

Layout is the operator's explicit override of SPEC.md §8's ASCII mock (see
the M7 design-decision message): a top-down "seating" of the table — DEALER
above, THE TABLE (chamber) in the middle, YOU below — in the left column,
with a fixed right rail (recommendation/analysis + the plain-language event
LOG) that never moves regardless of what the left column shows. Every listed
§8 element is still present; only the arrangement changed.

`render_dashboard` is a **pure function of a `DashboardViewModel`** — it never
solves anything and never touches `GameState`/`SearchResult` mutably. That
split is what lets `app.py` keep the solver off the render path (SPEC.md §7.5
/ the M7 acceptance criterion): a `SearchResult` is computed once in a
background worker and handed here unchanged on every redraw.

**Colour is never the sole carrier of meaning** (SPEC.md §8, reaffirmed by
the operator: "it will need to work without colour... separation is also
important"). Every colour-coded element below carries a text label, and
`tests/test_tui.py::test_dashboard_readable_with_colour_stripped` renders
this module's output through a `no_color=True` Console and asserts every
meaning survives.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich import box
from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from buckshotcalc.engine.rules import Rules
from buckshotcalc.engine.solver import SearchResult
from buckshotcalc.engine.state import GameState, Item, Player, Shell
from buckshotcalc.tui import analysis, theme

# ---------------------------------------------------------------------------
# View model — everything render_dashboard needs, already computed
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DashboardViewModel:
    """A snapshot ready to render — no solving happens downstream of this."""

    state: GameState
    result: SearchResult | None  # None while no solve has completed yet
    solving: bool  # a background solve is currently outstanding
    reload_table_missing: bool  # SPEC.md §7.7 hazard — see app.py
    show_analysis: bool  # `[a]` toggle
    log: tuple[str, ...] = ()  # last few `Session.log` lines, oldest first
    prompt: str = ""  # the foot prompt line: names the actor + pending question
    status: str = ""  # a transient error/notice (e.g. undo confirmation, a raised SessionError)
    round_number: int = 1
    seat: Player = Player.PLAYER  # the operator's seat; fixed in v1
    item_cursor: int = -1  # ←/→ selection over the mover's held items; -1 = none
    prompt_options: tuple[str, ...] = ()  # the outstanding prompt's keys, in order
    prompt_cursor: int = -1  # which of `prompt_options` ←/→ has selected
    show_help: bool = False  # `[?]` overlay
    item_letters: tuple[tuple[str, str], ...] = ()  # (letter, item name), for the overlay


# ---------------------------------------------------------------------------
# Small presentation helpers
# ---------------------------------------------------------------------------


def _bar(fraction: float, width: int = 12) -> str:
    fraction = max(0.0, min(1.0, fraction))
    filled = round(fraction * width)
    return theme.BAR_FILLED * filled + theme.BAR_EMPTY * (width - filled)


def _hp_bar(hp: int, max_hp: int, width: int = 8) -> str:
    return _bar(hp / max_hp if max_hp else 0.0, width)


def _item_short_name(item: Item) -> str:
    """A compact display name, derived from `Item`, not from a `rules.toml`
    value — the item set itself is engine-owned; this is purely cosmetic
    spacing for a narrow terminal column.

    Multi-word names are reduced to their final word ("magnifying_glass" ->
    "glass", "expired_medicine" -> "medicine"), which is what an operator
    calls them anyway and what keeps the YOU panel on one line instead of
    wrapping mid-name. Derived by rule rather than by a lookup table so a new
    item needs no edit here; the current item set has no last-word collision.
    """
    return item.config_name.rsplit("_", 1)[-1]


def _no_choices_note(vm: DashboardViewModel) -> Text:
    """Why there is nothing to rank.

    A Dealer node is a policy-evaluation node, not a choice (SPEC.md §7.2):
    the Dealer's move is determined, so there are no alternatives to weigh.
    Rendering an empty table here reads as a bug; saying so reads as an answer.
    """
    if vm.state.winner() is not None:
        who = "you" if vm.state.winner() is vm.seat else "the DEALER"
        return Text(f"round over — {who} won.", style="dim")
    if vm.state.turn is not vm.seat:
        return Text(
            "the DEALER is to move — its policy is fixed (SPEC.md §3.3), "
            "so there is nothing here to choose between. Record what it does.",
            style="dim",
        )
    return Text("no legal actions.", style="dim")


def _compact_label(label: str) -> str:
    """Shorten item names inside an action label so the rail matches the seat
    panels ("USE MAGNIFYING_GLASS" -> "USE GLASS"). Derived from `Item`, so a
    new item needs no edit here.
    """
    for item in Item:
        long = item.name
        short = _item_short_name(item).upper()
        if long != short:
            label = label.replace(long, short)
    return label


def _chamber_line(state: GameState) -> Text:
    text = Text()
    for i, slot in enumerate(state.chamber.slots):
        if slot == Shell.LIVE:
            glyph, color, label = theme.LIVE_SLOT_GLYPH, theme.LIVE, "LIVE"
        elif slot == Shell.BLANK:
            glyph, color, label = theme.BLANK_SLOT_GLYPH, theme.BLANK, "BLANK"
        else:
            glyph, color, label = theme.UNKNOWN_SLOT_GLYPH, "default", None
        marker = "▸" if i == 0 else " "
        text.append(f"{marker} {glyph}", style=color)
        # Colour is never the sole carrier: a resolved glyph also gets its
        # initial as text, so LIVE/BLANK survive a colour-stripped render.
        text.append(f" {label[0] if label else ' '}  ", style="dim")
    return text


def _table_panel(state: GameState) -> Panel:
    """"THE TABLE" — the shotgun/chamber surface, seated between DEALER and YOU."""
    summary = analysis.chamber_summary(state)
    body = Table.grid(padding=(0, 1))
    body.add_column()
    rows: list[RenderableType] = [_chamber_line(state), Text("▲ chambered", style="dim")]
    rows.append(
        Text.assemble(
            (f"LIVE {summary.total_live}", theme.LIVE),
            "    ",
            (f"BLANK {summary.total_blank}", theme.BLANK),
        )
    )
    rows.append(
        Text.assemble(
            (f"P(LIVE) chambered {_bar(summary.p_live)} {summary.p_live:.0%}", theme.LIVE),
        )
    )
    for r in rows:
        body.add_row(r)
    return Panel(body, title="THE TABLE", border_style="white", title_align="center")


def _seat_panel(
    title: str,
    hp: int,
    max_hp: int,
    items: tuple[tuple[Item, int], ...],
    sawed: bool,
    cuffed: bool,
    is_movers_turn: bool,
    numbered: bool,
    cursor: int = -1,
) -> Panel:
    body = Table.grid(padding=(0, 1))
    body.add_column()
    body.add_row(Text(f"HP {_hp_bar(hp, max_hp)} {hp}/{max_hp}"))
    if items:
        key_map = analysis.build_item_key_map() if numbered else {}
        cells = []
        for i, (item, n) in enumerate(items):
            # A count of one is the common case and adds nothing; only a
            # stack is worth the two characters.
            count = f" x{n}" if n > 1 else ""
            prefix = f"[{i + 1}/{key_map[item]}] " if numbered else ""
            cells.append(f"{prefix}{_item_short_name(item)}{count}")
        # Two per row (the operator's chosen mock): eight items stay four
        # bounded rows instead of one line that wraps mid-name.
        wells = Table.grid(padding=(0, 2))
        wells.add_column()
        wells.add_column()
        for i in range(0, len(cells), 2):
            row = []
            for j in (i, i + 1):
                if j >= len(cells):
                    row.append(Text(""))
                elif j == cursor:
                    # The selection has to be *visible* or it is not
                    # navigation: reverse video plus ‹› so it survives mono.
                    row.append(Text(f"‹{cells[j]}›", style="reverse bold"))
                else:
                    row.append(Text(f" {cells[j]}"))
            wells.add_row(*row)
        body.add_row(wells)
    else:
        body.add_row(Text("(no items)", style="dim"))
    flags = []
    if sawed:
        flags.append(theme.SAWED_FLAG)
    if cuffed:
        flags.append(theme.CUFFED_FLAG)
    flag_line = "⚑ " + " ".join(flags) if flags else ""
    if is_movers_turn:
        flag_line = (flag_line + "  " if flag_line else "") + "◀ TURN"
    if flag_line:
        body.add_row(Text(flag_line, style=theme.WARNING if flags else "bold"))
    return Panel(body, title=title, border_style="white", title_align="center")


def _left_column(state: GameState, item_cursor: int = -1) -> RenderableType:
    dealer = _seat_panel(
        "DEALER",
        state.hp[Player.DEALER],
        state.max_hp,
        tuple(state.items_of(Player.DEALER).held()),
        state.sawed and state.turn is Player.DEALER,
        state.is_cuffed(Player.DEALER),
        is_movers_turn=(state.turn is Player.DEALER),
        numbered=False,
        cursor=item_cursor if state.turn is Player.DEALER else -1,
    )
    table = _table_panel(state)
    you = _seat_panel(
        "YOU",
        state.hp[Player.PLAYER],
        state.max_hp,
        tuple(state.items_of(Player.PLAYER).held()),
        state.sawed and state.turn is Player.PLAYER,
        state.is_cuffed(Player.PLAYER),
        is_movers_turn=(state.turn is Player.PLAYER),
        numbered=True,
        cursor=item_cursor if state.turn is Player.PLAYER else -1,
    )
    return Group(dealer, table, you)


# ---------------------------------------------------------------------------
# Right rail
# ---------------------------------------------------------------------------


def _recommendation_block(vm: DashboardViewModel) -> RenderableType:
    if vm.reload_table_missing:
        return Text(
            "RELOAD TABLE NOT BUILT\n"
            "Recommendations unavailable (SPEC.md §7.7): the exact reload "
            "fixed point takes on the order of tens of minutes at shipped "
            "scale and has never completed a sweep. The tool will not "
            "block waiting on it. See docs/decisions-pending.md.",
            style=theme.WARNING,
        )
    if vm.solving or vm.result is None:
        return Text("solving…", style="dim")

    result = vm.result
    alts = analysis.ranked_alternatives(result, vm.seat)
    if not alts:
        return Group(
            Text(f"P(win) = {result.value:.1%}", style=theme.RECOMMENDED),
            _no_choices_note(vm),
        )

    rows = Table.grid(padding=(0, 1))
    rows.add_column()
    rows.add_column(justify="right")
    rows.add_column()
    for alt in alts:
        marker = "▶" if alt.is_best else " "
        style = theme.RECOMMENDED if alt.is_best else theme.ALTERNATIVE
        mark = theme.WASTED_MARK if alt.wasted else ""
        rows.add_row(
            Text(f"{marker} {_compact_label(alt.label)}", style=style),
            Text(f"{alt.value:.1%}", style=style),
            Text(mark, style=theme.WARNING),
        )
    parts: list[RenderableType] = [rows]
    if result.cap_reached:
        parts.append(
            Text(
                "SEARCH CAP REACHED — truncated subtree, value is provisional "
                "(SPEC.md §7.5).",
                style=theme.WARNING,
            )
        )
    return Group(*parts)


def _analysis_block(vm: DashboardViewModel) -> RenderableType:
    if vm.result is None:
        return Text("solving…", style="dim")
    result = vm.result

    slot_table = Table(
        title="Per-slot P(live)", show_header=True, expand=True, box=box.SIMPLE
    )
    slot_table.add_column("Slot")
    slot_table.add_column("P(live)")
    slot_table.add_column("Status")
    for sp in analysis.slot_probabilities(vm.state):
        status = sp.resolved.name if sp.resolved is not None else "unresolved"
        color = theme.LIVE if sp.p_live >= 0.5 else theme.BLANK
        slot_table.add_row(str(sp.index), f"{sp.p_live:.0%}", Text(status, style=color))

    items_table = Table(
        title="Per-item valuation", show_header=True, expand=True, box=box.SIMPLE
    )
    items_table.add_column("Item")
    items_table.add_column("P(win)")
    items_table.add_column("")
    valuations = analysis.item_valuations(result, vm.seat)
    for iv in valuations:
        items_table.add_row(
            _compact_label(iv.label),
            f"{iv.value:.1%}",
            theme.WASTED_MARK if iv.wasted else "",
        )

    diagnostics = Text(
        f"nodes evaluated: {result.nodes:,}\n"
        f"search cap reached: {'yes' if result.cap_reached else 'no'}",
        style="dim",
    )
    blocks: list[RenderableType] = [slot_table]
    if valuations:
        blocks.append(items_table)
    else:
        blocks.append(_no_choices_note(vm))
    blocks.append(diagnostics)
    return Group(*blocks)


def _log_block(log: tuple[str, ...]) -> RenderableType:
    if not log:
        return Text("(no events yet)", style="dim")
    return Group(*(Text(line) for line in log))


def _right_rail(vm: DashboardViewModel) -> RenderableType:
    """The rail: recommendation-or-analysis above, the event LOG below.

    Two stacked panels rather than one tall box, so the rail keeps the same
    boxed rhythm as the left column's DEALER / THE TABLE / YOU instead of
    reading as a single short box floating beside three.
    """
    top = _analysis_block(vm) if vm.show_analysis else _recommendation_block(vm)
    top_title = "ANALYSIS BOARD" if vm.show_analysis else "RECOMMENDATION"
    return Group(
        Panel(top, title=top_title, border_style="white", title_align="center"),
        Panel(_log_block(vm.log), title="LOG", border_style="white", title_align="center"),
    )


# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------


def _prompt_line(vm: DashboardViewModel) -> Text:
    if vm.status:
        return Text(f"▸ {vm.status}", style=theme.WARNING)
    if not vm.prompt:
        return Text("▸ ready", style="dim")
    line = Text(f"▸ {vm.prompt}", style="bold")
    # Show ←/→ position within the prompt's own options, so the secondary
    # navigation path is visible rather than invisible state.
    if vm.prompt_options and vm.prompt_cursor >= 0:
        line.append("   ")
        for i, opt in enumerate(vm.prompt_options):
            if i:
                line.append(" ")
            if i == vm.prompt_cursor:
                line.append(f"‹{opt}›", style="reverse bold")
            else:
                line.append(f" {opt} ", style="dim")
        line.append("  ↵ to confirm", style="dim")
    return line


def _help_overlay(vm: DashboardViewModel, rules: Rules) -> Panel:
    """The `[?]` overlay: the whole key map, including the item letters.

    SPEC.md §9's table plus the M7 extensions (target-first shot entry, the
    `y`/`n` medicine keys of SPEC.md §15.15, ESC, and arrow navigation). The
    item letters are listed here because the footer shows only the numbers.
    """
    groups: list[tuple[str, tuple[tuple[str, str], ...]]] = [
        (
            "RECORD WHAT HAPPENED",
            (
                ("s / d", "target: the shot was at self / at the dealer"),
                ("l / b", "result: the shell was live / blank"),
                (f"1-{rules.items.max_slots}", "use the item in that slot"),
                ("g", "magnifying glass, then l / b"),
                ("p", "burner phone: slot, then l / b"),
                ("y / n", "expired medicine: healed / harmed (SPEC.md §15.15)"),
            ),
        ),
        (
            "FIX AND NAVIGATE",
            (
                ("u", "undo — unbounded, and it says what it undid"),
                ("e", "edit any field directly (desync recovery)"),
                ("n", "new load — same round, health carries"),
                ("r", "new round — health resets"),
                ("esc", "cancel a half-entered event"),
                ("← →", "move the selection; ↵ confirms it"),
            ),
        ),
        (
            "VIEW",
            (
                ("a", "toggle the analysis board"),
                ("?", "this overlay"),
                ("q", "quit"),
            ),
        ),
    ]
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold", justify="right")
    grid.add_column()
    for title, rows in groups:
        grid.add_row("", Text(title, style="bold"))
        for k, meaning in rows:
            grid.add_row(k, Text(meaning, style="dim"))
        grid.add_row("", "")
    if vm.item_letters:
        grid.add_row("", Text("ITEM LETTERS", style="bold"))
        grid.add_row(
            "",
            Text(
                "  ".join(f"{letter}={name}" for letter, name in vm.item_letters),
                style="dim",
            ),
        )
        grid.add_row(
            "",
            Text(
                "numbers follow what is on screen; letters never move.",
                style="dim",
            ),
        )
    return Panel(
        grid,
        title="KEYS",
        subtitle="any key closes this",
        border_style="white",
        title_align="center",
    )


def _keybind_line(rules: Rules) -> Text:
    max_slot = rules.items.max_slots
    return Text(
        f"[s/d] target  [l/b] result  [1-{max_slot}] item  [g] glass  [p] phone  "
        "[u] undo  [n] new load  [r] new round  [e] edit  [a] analysis  "
        "[esc] cancel  [?] help  [q] quit",
        style="dim",
    )


def _footer(vm: DashboardViewModel, rules: Rules) -> Group:
    return Group(_prompt_line(vm), _keybind_line(rules))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def render_dashboard(vm: DashboardViewModel, rules: Rules) -> Group:
    """The whole dashboard, as one renderable — the sole entry point `app.py` calls.

    Never solves; every value here is read from `vm`. Layout: a left column
    (DEALER / THE TABLE / YOU, top to bottom) beside a fixed right rail
    (recommendation-or-analysis, then the event LOG), with a full-width
    footer below (operator's M7 layout decision, overriding SPEC.md §8's
    single-column mock — every element §8 lists is still present).
    """
    header = Text(
        f"BUCKSHOTCALC · GAMBLE LIMITED LTD — ROUND {vm.round_number} · "
        f"MAX HP {vm.state.max_hp}",
        style="bold",
    )
    if vm.show_help:
        return Group(header, _help_overlay(vm, rules), _footer(vm, rules))
    columns = Table.grid(padding=(0, 1), expand=True)
    columns.add_column(ratio=3)
    columns.add_column(ratio=2)
    columns.add_row(_left_column(vm.state, vm.item_cursor), _right_rail(vm))
    return Group(header, columns, _footer(vm, rules))
