# BuckshotCalc

**Gamble Limited Ltd — Internal**
Confidential. Private repository. Not for distribution.

A real-time decision assistant for **Buckshot Roulette**. Feed it what happens at
the table; it returns the play with the highest probability of winning the round,
ranked against every alternative, with the reasoning behind it.

Not a shell-odds calculator — an exact game-tree solver. Anyone can compute
`live / (live + blank)`. The value is in the decisions that ratio doesn't answer:
whether an information item is worth spending, whether a marginal gamble is
correct at your current health, and when the Dealer's own policy will beat it for
you.

## Status

**Specification approved; v1 implementation in progress.**

- [`SPEC.md`](SPEC.md) — full engineering specification. Read this first.
- [`rules.toml`](buckshotcalc/rules.toml) — authoritative game rules, with confidence levels
  and sources. The solver is only as correct as this file.

## Design in one paragraph

Shooting yourself with a blank costs nothing *and* returns the turn to you, so
the naive baseline is "shoot yourself when `P(blank) >= 50%`". Every interesting
decision is a deviation from that baseline driven by lethality, turn economy,
item leverage, and the value of information. The solver derives all four from
the game tree rather than encoding them as rules, and maximizes exactly one
quantity: `P(win the current round)`.

## Roadmap

| Version | Scope |
|---|---|
| **v1** | Dealer mode. Exact solver against the Dealer's deterministic policy. All base + Double or Nothing items. TUI, item-value tables, Monte Carlo verification |
| **v2** | Multiplayer heads-up. CFR engine with mixed strategies and information-leakage warnings |
| **v3** | Adaptive opponent profiling; 3–4 player support |

## Stack

Python ≥3.11 · [Textual](https://textual.textualize.io/) TUI · stdlib `tomllib` ·
`pytest`. The engine is pure stdlib and remains importable without the TUI.

## For implementing agents

Start at [`SPEC.md` §0](SPEC.md). Non-negotiables:

- Do not invent game rules. If it isn't in §3, it isn't established.
- Do not hardcode anything that appears in `rules.toml`.
- Build in the §14 milestone order; each has acceptance criteria.
- Correctness is verified two ways (§12), and neither is optional — a wrong
  solver looks exactly as confident as a correct one.

---

*Gamble Limited Ltd — Internal. Confidential.*
