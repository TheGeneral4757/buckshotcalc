"""The BuckshotCalc dashboard and its input loop (SPEC.md §8, §9).

Layout and interaction follow the operator's M7 design-decision message,
which overrides SPEC.md §8's ASCII mock and extends §9's key table where it
was silent (beer/inverter/medicine observations, the item letter map, ESC-
to-cancel). Every element §8/§9 lists is still present; see `panels.py`'s
module docstring for the layout rationale.

Textual/rich only — the third-party layer CLAUDE.md reserves for this module,
`panels.py`, and `theme.py`. All game logic lives in `session.py`/`analysis.py`
(stdlib) and `buckshotcalc.engine`; this module wires keypresses to `Session`
methods and renders `panels.render_dashboard` from a cached `SearchResult`.

**The solver never runs on the render path** (SPEC.md §7.5 / M7 acceptance
criterion): every state-changing event schedules a background solve
(`_solve`, run via `asyncio.to_thread` inside a textual worker); `_refresh`
only ever reads `self._result`, a value already computed and cached. A stale
in-flight solve that finishes against an old state is discarded rather than
overwriting a newer one.

**The reload-table hazard (SPEC.md §7.7)**: at shipped `rules.toml` scale the
reload fixed point takes on the order of 19 minutes per sweep and has never
completed a run (docs/decisions-pending.md items 1-3). This app therefore
never calls `Solver.evaluate`/`value` speculatively — `_solve` checks
`Solver.has_cached_reload_table()` first, and if no table is cached it shows
a persistent yellow status condition instead of attempting (and hanging on) a
build. It does not auto-start a build in the background either: that would
silently burn CPU for the length of a session with no operator consent, which
is exactly the kind of engineering tradeoff CLAUDE.md says belongs in
`docs/decisions-pending.md`, not a silent default — see the entry there.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Input, Static

from buckshotcalc.engine.rules import Rules, load_rules
from buckshotcalc.engine.solver import SearchResult, Solver
from buckshotcalc.engine.state import (
    ChamberState,
    GameMode,
    GameState,
    Item,
    ItemCounts,
    Player,
    Shell,
)
from buckshotcalc.tui import analysis, panels
from buckshotcalc.tui.session import Session, SessionError

_SHOT_KEYS = {"l": Shell.LIVE, "b": Shell.BLANK}


def _default_state(rules: Rules) -> GameState:
    """A plausible bootstrap state (not a game rule — the operator overwrites
    this immediately via `[n]`/`[r]`/`[e]`). Uses the config's minimums for
    the chamber and its largest declared `max_hp`.
    """
    live, blank = rules.shells.min_live, rules.shells.min_blank
    max_hp = rules.health.possible_max_hp[-1]
    chamber = ChamberState.create(tuple([None] * (live + blank)), live, blank)
    return GameState.create(
        chamber=chamber,
        hp=(max_hp, max_hp),
        max_hp=max_hp,
        turn=Player.PLAYER,
        items=(ItemCounts.empty(), ItemCounts.empty()),
    )


def _actor_word(player: Player) -> str:
    return "you" if player is Player.PLAYER else "the DEALER"


@dataclass
class _Pending:
    """A partially-entered event awaiting its next keypress.

    Shot entry is **target first** (operator decision): `s`/`d` names where
    the gun pointed, then `l`/`b` says what came out — the order the events
    actually happen in. `via_steal` names the item being stolen when this
    chain was opened by Adrenaline (`steal()` is called instead of the plain
    `record_*` method). `prompt` is the exact sentence shown on the foot
    prompt line while this is outstanding.
    """

    kind: str
    prompt: str
    at_self: bool | None = None
    shell: Shell | None = None
    phone_index: int | None = None
    via_steal: Item | None = None
    options: tuple[str, ...] = ()
    """Keys this prompt accepts, in display order.

    Keys stay the primary interaction (operator decision); `options` exists so
    ←/→ can walk the same choices and `enter` submit one, without arrows
    becoming a second, divergent code path — an arrow just picks a key and
    hands it to the very same dispatch a keypress would.
    """


class BuckshotApp(App[None]):
    """`buckshotcalc` console-script entry point (SPEC.md §8, §9)."""

    CSS = """
    Screen { align: center top; }
    #board { width: 100%; height: 1fr; }
    #cmdbar { dock: bottom; height: 3; }
    """

    def __init__(self, rules_path: Path | None = None) -> None:
        super().__init__()
        self.rules: Rules = load_rules(rules_path)
        self.mode = GameMode.BASE
        self.session = Session(self.rules, self.mode, _default_state(self.rules))
        self.solver = Solver(self.rules, self.mode)
        self._item_letters = analysis.build_item_key_map()
        self._letter_to_item = {v: k for k, v in self._item_letters.items()}

        self._result: SearchResult | None = None
        self._solving = False
        self._reload_table_missing = False
        self._show_analysis = False
        self._show_help = False
        self._round_number = 1
        self._pending: _Pending | None = None
        self._status: str = ""
        self._cursor = 0  # ←/→ selection index: over held items, or a prompt's options

    # -- composition ------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Vertical(Static(id="board"), id="container")
        yield Input(placeholder="", id="cmdbar")

    def on_mount(self) -> None:
        bar = self.query_one("#cmdbar", Input)
        bar.display = False
        bar.can_focus = False  # otherwise it silently steals every keypress
        self.set_focus(None)
        self._refresh()
        self._request_solve()

    # -- rendering (no solving happens here) -------------------------------

    def _prompt_text(self) -> str:
        if self._pending is not None:
            return self._pending.prompt
        return ""

    def _refresh(self) -> None:
        choices = self._choices()
        cursor = self._cursor % len(choices) if choices else -1
        pending_opts = self._pending.options if self._pending is not None else ()
        vm = panels.DashboardViewModel(
            state=self.session.state,
            result=self._result,
            solving=self._solving,
            reload_table_missing=self._reload_table_missing,
            show_analysis=self._show_analysis,
            log=self.session.recent_log(5),
            prompt=self._prompt_text(),
            status=self._status,
            round_number=self._round_number,
            seat=Player.PLAYER,
            item_cursor=-1 if self._pending is not None else cursor,
            prompt_options=pending_opts,
            prompt_cursor=cursor if pending_opts else -1,
            show_help=self._show_help,
            item_letters=tuple(
                (self._item_letters[item], item.config_name)
                for item in sorted(Item, key=lambda it: it.value)
            ),
        )
        renderable = panels.render_dashboard(vm, self.rules)
        self.query_one("#board", Static).update(renderable)

    # -- background solving -------------------------------------------------

    def _request_solve(self) -> None:
        self.run_worker(self._solve(), exclusive=True, group="solve")

    async def _solve(self) -> None:
        state = self.session.state
        if not self.solver.has_cached_reload_table():
            self._reload_table_missing = True
            self._solving = False
            self._refresh()
            return
        self._reload_table_missing = False
        self._solving = True
        self._refresh()
        result = await asyncio.to_thread(self.solver.evaluate, state)
        if state == self.session.state:
            self._result = result
            self._solving = False
            self._refresh()

    # -- input dispatch (SPEC.md §9, extended per the M7 design decision) ---

    def on_key(self, event) -> None:
        if self.query_one("#cmdbar", Input).display:
            return  # command bar has focus; handled by on_input_submitted
        key = event.key
        self._status = ""
        self._show_help = False
        if key == "escape" and self._pending is not None:
            cancelled = self._pending.prompt
            self._pending = None
            self._status = f'cancelled: "{cancelled}"'
            self._refresh()
            return
        if key == "question_mark" or getattr(event, "character", None) == "?":
            self._show_help = True
            self._refresh()
            return
        if key in ("left", "right", "up", "down", "enter"):
            self._dispatch_arrow(key)
            self._refresh()
            return
        self._cursor = 0
        try:
            self._dispatch(key)
        except SessionError as exc:
            self._status = str(exc)
        self._refresh()

    def _slot_keys(self) -> tuple[str, ...]:
        """The chamber slot indices, as the digit keys that name them."""
        return tuple(str(i) for i in range(len(self.session.state.chamber.slots)))

    def _choices(self) -> tuple[str, ...]:
        """What ←/→ currently walks: a prompt's options, else our held items."""
        if self._pending is not None:
            return self._pending.options
        held = self._held_items(self.session.state.turn)
        return tuple(str(i + 1) for i in range(len(held)))

    def _dispatch_arrow(self, key: str) -> None:
        """Arrow navigation — the operator's secondary path (keys stay primary).

        ←/→ (and ↑/↓) move a selection over whatever is currently choosable:
        the outstanding prompt's options, or the mover's held items. `enter`
        submits the selected key through the ordinary `_dispatch` path, so
        arrows can never reach a branch a keypress could not.
        """
        choices = self._choices()
        if not choices:
            self._status = "nothing to select here"
            return
        if key == "enter":
            selected = choices[self._cursor % len(choices)]
            self._cursor = 0
            try:
                self._dispatch(selected)
            except SessionError as exc:
                self._status = str(exc)
            return
        step = 1 if key in ("right", "down") else -1
        self._cursor = (self._cursor + step) % len(choices)

    def _dispatch(self, key: str) -> None:
        if self._pending is not None:
            self._dispatch_pending(key)
            return

        if key in ("s", "d"):
            self._begin_shot(at_self=(key == "s"))
            return
        if key == "g":
            self._begin_item_use(Item.MAGNIFYING_GLASS, via_steal=None)
            return
        if key == "p":
            self._begin_item_use(Item.BURNER_PHONE, via_steal=None)
            return
        if key == "u":
            self.session.undo()
            self._status = self.session.log[-1]  # "undo must say what it undid"
            self._request_solve()
            return
        if key == "a":
            self._show_analysis = not self._show_analysis
            return
        if key == "q":
            self.exit()
            return
        if key == "n":
            self._open_cmdbar("new-load", "live blank  (e.g. 3 3)")
            return
        if key == "r":
            self._open_cmdbar("new-round", "live blank [max_hp]  (e.g. 3 3 4)")
            return
        if key == "e":
            self._open_cmdbar("edit", "field ... — see docs/decisions-pending.md")
            return
        item = self._item_from_key(key, self._held_items(self.session.state.turn))
        if item is not None:
            self._begin_item_use(item, via_steal=None)
            return

    def _held_items(self, player: Player) -> tuple[Item, ...]:
        return tuple(item for item, _n in self.session.state.items_of(player).held())

    def _item_from_key(self, key: str, held: tuple[Item, ...]) -> Item | None:
        """Digit `N` selects the Nth held item (screen order); a fixed letter
        also selects an item, stable across the session regardless of what
        is currently held (operator decision: "numbers AND letters both
        accepted").
        """
        if key.isdigit() and key != "0":
            idx = int(key)
            if 1 <= idx <= len(held):
                return held[idx - 1]
            return None
        item = self._letter_to_item.get(key)
        if item is not None and item in held:
            return item
        return None

    def _begin_shot(self, *, at_self: bool) -> None:
        actor = _actor_word(self.session.state.turn)
        target = "himself" if at_self else ("you" if actor.startswith("the") else "the DEALER")
        prompt = f"{actor} shot {target} — live or blank?  [l] [b]"
        self._pending = _Pending(
            kind="shot_result", prompt=prompt, at_self=at_self, options=("l", "b")
        )

    def _begin_item_use(self, item: Item, *, via_steal: Item | None) -> None:
        """Start (or immediately finish) using `item`.

        `via_steal` is set when this use is Adrenaline's stolen item — the
        terminal call routes to `session.steal(...)` instead of `use_item`/
        `record_*`.
        """
        actor = _actor_word(self.session.state.turn)
        if item in (Item.CIGARETTES, Item.HANDCUFFS, Item.HANDSAW):
            if via_steal is not None:
                self.session.steal(via_steal)
            else:
                self.session.use_item(item)
            self._request_solve()
            return
        # The Dealer's information items are used PRIVATELY: we watch it look,
        # we never see what it saw. Asking the operator "live or blank?" here
        # and feeding the answer to `record_glass`/`record_phone` would resolve
        # the slot in OUR chamber from information we do not have, and would
        # leave `dealer_knows` empty — exactly backwards, and CLAUDE.md's named
        # single easiest way to make every recommendation silently wrong.
        # A steal is different: an item Adrenaline took is used by US, so its
        # answer really is ours to see, and it keeps the normal routing.
        dealer_moving = self.session.state.turn is not Player.PLAYER
        if dealer_moving and via_steal is None and item in Session.DEALER_INFO_ITEMS:
            if item is Item.MAGNIFYING_GLASS:
                # The Dealer glassed the chambered round: the slot is known.
                self._record_dealer_info(0, item)
            else:
                prompt = (
                    f"{actor} used PHONE — which slot did it check? "
                    "(you cannot see the answer)  [0-9]"
                )
                self._pending = _Pending(
                    kind="dealer_phone_index", prompt=prompt, options=self._slot_keys()
                )
            return
        if item is Item.MAGNIFYING_GLASS:
            prompt = f"{actor} used GLASS — live or blank?  [l] [b]"
            self._pending = _Pending(
                kind="glass_shell", prompt=prompt, via_steal=via_steal, options=("l", "b")
            )
            return
        if item is Item.BURNER_PHONE:
            prompt = f"{actor} used PHONE — which slot?  [0-9]"
            self._pending = _Pending(
                kind="phone_index",
                prompt=prompt,
                via_steal=via_steal,
                options=self._slot_keys(),
            )
            return
        if item is Item.BEER:
            prompt = f"{actor} drank BEER — live or blank?  [l] [b]"
            self._pending = _Pending(
                kind="beer_shell", prompt=prompt, via_steal=via_steal, options=("l", "b")
            )
            return
        if item is Item.INVERTER:
            if self.session.state.chamber.slots[0] is not None:
                if via_steal is not None:
                    self.session.steal(via_steal)
                else:
                    self.session.record_inverter()
                self._request_solve()
            else:
                prompt = f"{actor} used INVERTER — what was it before?  [l] [b]"
                self._pending = _Pending(
                    kind="inverter_shell",
                    prompt=prompt,
                    via_steal=via_steal,
                    options=("l", "b"),
                )
            return
        if item is Item.EXPIRED_MEDICINE:
            prompt = f"{actor} took MEDICINE — healed or harmed?  [y] [n]"
            self._pending = _Pending(
                kind="medicine_outcome",
                prompt=prompt,
                via_steal=via_steal,
                options=("y", "n"),
            )
            return
        if item is Item.ADRENALINE:
            opponent = self.session.state.turn.other
            prompt = f"{actor} used ADRENALINE — steal which item from {_actor_word(opponent)}?"
            self._pending = _Pending(
                kind="adrenaline_target",
                prompt=prompt,
                options=tuple(
                    str(i + 1) for i in range(len(self._held_items(opponent)))
                ),
            )
            return
        self._status = f"{item.name}: no input handler"

    def _record_dealer_info(self, slot_index: int, item: Item) -> None:
        """Record a Dealer information action without learning its answer.

        Consumes the Dealer's item and adds the slot to `dealer_knows`; our
        own chamber is left untouched, because we did not see what it saw.
        """
        try:
            self.session.record_dealer_info_action(slot_index, item)
        except SessionError as exc:
            self._status = str(exc)
            self._pending = None
            return
        self._request_solve()

    def _dispatch_pending(self, key: str) -> None:
        p = self._pending
        assert p is not None

        if p.kind == "shot_result":
            if key not in _SHOT_KEYS:
                return
            self.session.record_shot(at_self=p.at_self, shell=_SHOT_KEYS[key])
            self._pending = None
            self._request_solve()
            return

        if p.kind == "glass_shell":
            if key not in _SHOT_KEYS:
                return
            shell = _SHOT_KEYS[key]
            if p.via_steal is not None:
                self.session.steal(p.via_steal, shell=shell)
            else:
                self.session.record_glass(shell)
            self._pending = None
            self._request_solve()
            return

        if p.kind == "dealer_phone_index":
            if not key.isdigit():
                return
            self._record_dealer_info(int(key), Item.BURNER_PHONE)
            self._pending = None
            return

        if p.kind == "phone_index":
            if not key.isdigit():
                return
            actor = _actor_word(self.session.state.turn)
            self._pending = _Pending(
                kind="phone_shell",
                prompt=f"{actor} used PHONE on slot {key} — live or blank?  [l] [b]",
                phone_index=int(key),
                via_steal=p.via_steal,
                options=("l", "b"),
            )
            return
        if p.kind == "phone_shell":
            if key not in _SHOT_KEYS:
                return
            shell = _SHOT_KEYS[key]
            if p.via_steal is not None:
                self.session.steal(p.via_steal, shell=shell, phone_slot=p.phone_index)
            else:
                self.session.record_phone(p.phone_index, shell)
            self._pending = None
            self._request_solve()
            return

        if p.kind == "beer_shell":
            if key not in _SHOT_KEYS:
                return
            shell = _SHOT_KEYS[key]
            if p.via_steal is not None:
                self.session.steal(p.via_steal, shell=shell)
            else:
                self.session.record_beer(shell)
            self._pending = None
            self._request_solve()
            return

        if p.kind == "inverter_shell":
            if key not in _SHOT_KEYS:
                return
            shell = _SHOT_KEYS[key]
            if p.via_steal is not None:
                self.session.steal(p.via_steal, pre_shell=shell)
            else:
                self.session.record_inverter(pre_shell=shell)
            self._pending = None
            self._request_solve()
            return

        if p.kind == "medicine_outcome":
            # No §9 key covers this observation; `y`/`n` are a documented
            # extension — see SPEC.md §15.15.
            if key not in ("y", "n"):
                return
            healed = key == "y"
            if p.via_steal is not None:
                self.session.steal(p.via_steal, healed=healed)
            else:
                self.session.record_expired_medicine(healed)
            self._pending = None
            self._request_solve()
            return

        if p.kind == "adrenaline_target":
            opponent = self.session.state.turn.other
            targets = self._held_items(opponent)
            item = self._item_from_key(key, targets)
            if item is None:
                return
            self._pending = None
            self._begin_item_use(item, via_steal=item)
            return

    # -- command bar (edit / new load / new round) --------------------------

    def _open_cmdbar(self, mode: str, placeholder: str) -> None:
        bar = self.query_one("#cmdbar", Input)
        bar.placeholder = f"{mode}> {placeholder}"
        bar.value = ""
        bar.can_focus = True
        bar.display = True
        bar.data = mode  # type: ignore[attr-defined]
        bar.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        bar = event.input
        mode = getattr(bar, "data", None)
        text = event.value.strip()
        bar.display = False
        bar.value = ""
        bar.can_focus = False
        self._status = ""
        try:
            if mode == "new-load":
                self._cmd_new_load(text)
            elif mode == "new-round":
                self._cmd_new_round(text)
            elif mode == "edit":
                self._cmd_edit(text)
        except (SessionError, ValueError) as exc:
            self._status = str(exc)
        self._request_solve()
        self._refresh()
        self.set_focus(None)

    def _cmd_new_load(self, text: str) -> None:
        live_s, blank_s = text.split()
        self.session.new_load(int(live_s), int(blank_s))

    def _cmd_new_round(self, text: str) -> None:
        parts = text.split()
        live, blank = int(parts[0]), int(parts[1])
        max_hp = int(parts[2]) if len(parts) > 2 else None
        self.session.new_round(live, blank, max_hp=max_hp)
        self._round_number += 1

    def _cmd_edit(self, text: str) -> None:
        """A small edit grammar for `[e]` desync recovery.

        `hp you|dealer N` · `maxhp N` · `item you|dealer <name> N` ·
        `sawed on|off` · `cuffed you|dealer on|off` · `turn you|dealer` ·
        `dealerknows i,j,k` · `chamber <pattern> unknown_live unknown_blank`
        where `<pattern>` is e.g. `L?B?` (`L`=live, `B`=blank, `?`=unresolved).
        """
        parts = text.split()
        if not parts:
            return
        cmd, *rest = parts

        def seat(name: str) -> Player:
            if name in ("you", "player"):
                return Player.PLAYER
            if name in ("dealer",):
                return Player.DEALER
            raise SessionError(f"edit: unknown seat {name!r}")

        if cmd == "hp":
            self.session.edit_hp(seat(rest[0]), int(rest[1]))
        elif cmd == "maxhp":
            self.session.edit_max_hp(int(rest[0]))
        elif cmd == "item":
            player = seat(rest[0])
            item = Item.from_config_name(rest[1])
            self.session.edit_item_count(player, item, int(rest[2]))
        elif cmd == "sawed":
            self.session.edit_sawed(rest[0] == "on")
        elif cmd == "cuffed":
            self.session.edit_cuffed(seat(rest[0]), rest[1] == "on")
        elif cmd == "turn":
            self.session.edit_turn(seat(rest[0]))
        elif cmd == "dealerknows":
            idxs = frozenset(int(x) for x in rest[0].split(",") if x != "")
            self.session.edit_dealer_knows(idxs)
        elif cmd == "chamber":
            pattern, ul, ub = rest[0], int(rest[1]), int(rest[2])
            slot_map = {"L": Shell.LIVE, "B": Shell.BLANK, "?": None}
            slots = tuple(slot_map[c] for c in pattern)
            self.session.edit_chamber(slots, ul, ub)
        else:
            raise SessionError(f"edit: unknown field {cmd!r}")


def main() -> None:
    BuckshotApp().run()


if __name__ == "__main__":
    main()
