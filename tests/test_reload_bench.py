"""Tests for buckshotcalc.sim.reload_bench (SPEC.md §7.7; M8.5).

The harness itself shipped without tests. These cover the one part of it
that can silently corrupt something outside the benchmark run: the `build`
subcommand writes to the reload table's on-disk cache, and that cache is
keyed by `Rules.fingerprint`.
"""

from __future__ import annotations

from buckshotcalc.engine.rules import default_rules
from buckshotcalc.sim.reload_bench import _build_rules, _rules_without_cache


def test_build_rules_is_a_no_op_without_a_samples_override():
    rules = default_rules()
    assert _build_rules(rules, None) is rules


def test_build_rules_leaves_the_cache_enabled():
    """`build` exists to populate the cache — unlike the benchmark subcommands."""
    rules = default_rules()
    assert _build_rules(rules, 8).solver.reload_table_cache is True
    assert _rules_without_cache(rules, 8).solver.reload_table_cache is False


def test_build_rules_restamps_the_fingerprint_when_samples_change():
    """A sample-count override must not inherit the shipped file's cache entry.

    `Rules.fingerprint` is the sha256 of the `rules.toml` bytes, so
    `dataclasses.replace` alone would leave a low-accuracy table claiming to
    be the shipped one — and with the cache on, the TUI would load it and
    trust it. Same hazard `sim/corpus.py`'s `_corpus_rules` documents.
    """
    rules = default_rules()
    built = _build_rules(rules, 8)

    assert built.solver.reload_item_draw_samples == 8
    assert built.fingerprint != rules.fingerprint, (
        "a different sample count must not share the shipped rules file's "
        "cache entry"
    )
    assert _build_rules(rules, 16).fingerprint != built.fingerprint


def test_build_rules_does_not_mutate_the_original():
    rules = default_rules()
    shipped_samples = rules.solver.reload_item_draw_samples
    _build_rules(rules, 8)
    assert rules.solver.reload_item_draw_samples == shipped_samples
