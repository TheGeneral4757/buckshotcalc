"""Display gating (docs/live-bridge.md section 6, rule 5): `shown` releases the screen."""

from __future__ import annotations

from buckshotcalc.tui.bridge import GATE_TIMEOUT, BridgeState, apply_event, display_released
from tests.test_bridge import ev, setup

SHOT = {"actor": "player", "target": "self", "shell": "blank", "damage": 1}


def gated_session():
    s, bs = setup(player={"handsaw": 1})
    bs.gate_on = True  # setup()'s hello has no `shown` flag
    return s, bs


def test_hello_flag_enables_gate():
    s, bs = setup()
    assert not bs.gate_on
    apply_event(s, ev("hello", mode="endless", shown=True), bs)
    assert bs.gate_on


def test_gated_until_shown():
    s, bs = gated_session()
    apply_event(s, ev("shot", **SHOT), bs, now=10.0)
    assert not display_released(bs, 10.5)
    res = apply_event(s, ev("shown", upto=bs.unshown_seq), bs, now=10.6)
    assert res.shown and display_released(bs, 10.6)


def test_timeout_releases():
    s, bs = gated_session()
    apply_event(s, ev("shot", **SHOT), bs, now=10.0)
    assert not display_released(bs, 10.0 + GATE_TIMEOUT - 0.1)
    assert display_released(bs, 10.0 + GATE_TIMEOUT)


def test_older_shown_does_not_release_newer_event():
    s, bs = gated_session()
    apply_event(s, ev("shot", **SHOT), bs, now=1.0)
    old = bs.unshown_seq
    apply_event(s, ev("item", actor="player", item="handsaw", stolen=False), bs, now=2.0)
    assert bs.unshown_seq > old
    apply_event(s, ev("shown", upto=old), bs, now=2.1)
    assert not display_released(bs, 2.1)


def test_shown_changes_nothing_else():
    s, bs = gated_session()
    apply_event(s, ev("shot", **SHOT), bs, now=1.0)
    state, log, status = s.state, list(s.log), bs.status
    res = apply_event(s, ev("shown", upto=bs.unshown_seq), bs, now=1.1)
    assert (s.state, list(s.log), bs.paused) == (state, log, None)
    assert res.status == status and not res.applied


def test_no_flag_never_gates():
    s, bs = setup()
    apply_event(s, ev("shot", **SHOT), bs, now=1.0)
    assert display_released(bs, 1.0)
    assert display_released(BridgeState(), 0.0)
