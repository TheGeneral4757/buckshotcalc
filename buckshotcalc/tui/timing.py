"""When the player SEES an event, relative to when the mod sent it (docs/live-bridge.md).

Offsets are seconds after the event's arrival. Source: the coordinator's animation-timing
research of the game decompile (file:line references to be added from that notes file).
ASSUMED = a guess, to be calibrated from a `--record` file using the mods `t` field.
"""

from __future__ import annotations

REVEAL_SCALE = 1.0  # 0 turns display gating off; settings will expose it later

# Player item use, by item name. Anything not listed is 0.0: beer, burner phone, medicine,
# glass and adrenaline are shown by their own outcome event (eject / phone / medicine / glass).
PLAYER_ITEM = {
    "handcuffs": 1.0,  # handcuffs visible 1.0 s after the hook (function returns 4.2 s)
    "cigarettes": 3.5,  # ASSUMED: heal shows at an animation-track call, total 5.0 s
    "handsaw": 1.5,  # ASSUMED
    "inverter": 1.5,  # ASSUMED (function returns 3.2 s)
}
DEALER_ITEM = 1.5  # ASSUMED: hand lerp + clip length unknown
PHONE = 1.5  # ASSUMED: dialogue types out, the hint is at the end; incrementDelay unknown
MEDICINE = 0.8  # HP display updates 0.8 s after the hook
LIVE_SHOT = 3.0  # sent at the bang; HP visibly changes ~3.0 s (dealer target) / 3.1 s (player)
WIRE_CUT = 4.0


def reveal_offset(event: dict) -> float:
    """Seconds after arrival until the screen shows this event's effect (before scaling)."""
    ev = event.get("ev")
    if ev == "shot":
        return LIVE_SHOT if event.get("shell") == "live" else 0.0
    if ev == "item":
        if event.get("actor") == "dealer":
            return DEALER_ITEM
        return PLAYER_ITEM.get(event.get("item"), 0.0)
    return {"phone": PHONE, "medicine": MEDICINE, "wire_cut": WIRE_CUT}.get(ev, 0.0)
