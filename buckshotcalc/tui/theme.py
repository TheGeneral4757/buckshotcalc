"""Colour palette and shared display glyphs for the dashboard (SPEC.md §8).

Textual/rich only (SPEC.md §0.1 (3) reserves this layer for
third-party UI deps). Every colour below is named for the meaning SPEC.md §8
assigns it so `panels.py` never repeats a raw colour string, and every one is
paired with a text label somewhere in `panels.py` — colour is never the sole
carrier of meaning (§8).
"""

from __future__ import annotations

# -- SPEC.md §8's colour table ------------------------------------------------

LIVE = "red"  # live shells, danger, lethal threat to the operator
BLANK = "cyan"  # blanks, safety
RECOMMENDED = "green"  # the recommended action
ALTERNATIVE = "grey62"  # ranked alternatives (dim grey)
WARNING = "yellow"  # warnings, uncertainty, search-cap reached

#: Panel borders. Not one of §8's five meanings — it carries no meaning at
#: all, which is the point: the redesign leans on borders and spacing for
#: separation so the five colours stay meaningful. Never a background: the
#: operator runs a translucent terminal, so nothing here may set one.
BORDER = "grey42"

# -- glyphs (SPEC.md §8's chamber mock) --------------------------------------

LIVE_SLOT_GLYPH = "●"  # ● resolved live
BLANK_SLOT_GLYPH = "○"  # ○ resolved blank
UNKNOWN_SLOT_GLYPH = "?"  # unresolved

WASTED_MARK = "✗"  # ✗ strictly-wasted action marker

BAR_FILLED = "█"  # █
BAR_EMPTY = "░"  # ░

HP_FULL = "♥"  # one point of health remaining
HP_LOST = "♡"  # one point of health already lost

ITEM_HELD = "●"  # one copy of an item held
ITEM_NONE = "·"  # an empty item slot

SAWED_FLAG = "SAWED OFF"
CUFFED_FLAG = "CUFFED"
