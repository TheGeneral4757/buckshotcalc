# BuckshotCalc — Engineering Specification

Engineering specification. MIT licensed; see LICENSE.

| | |
|---|---|
| Document | BuckshotCalc Engineering Specification |
| Version | 1.0 |
| Status | Approved for implementation |
| Date | 2026-09-02 |
| Owner | thestrongest |

---

## 0. How to use this document

This spec is written to be **executed by implementing agents without further
clarification**. Rules carry explicit confidence levels and sources. Where a
rule is uncertain, the spec states the default, marks it, and routes it to
`rules.toml` so it can be corrected without touching engine code.

Rules of engagement for implementers:

- **Do not invent game rules.** If a rule is not in §3, it is not established.
  Add it to §15 (Open Questions) and use the stated default.
- **Do not hardcode any value that appears in `rules.toml`.** The config is the
  single source of truth; the engine reads it.
- **Every claim in §3 is either `VERIFIED`, `LIKELY`, or `ASSUMED`.** Treat
  `ASSUMED` as provisional and make it cheap to change.
- Build in the milestone order in §14. Each milestone has acceptance criteria.

---


### 0.1 Engineering non-negotiables

These five rules govern every change to this codebase. Code throughout cites
them by number.

1. **Do not invent game rules.** If it is not in §3, it is not established.
   Use the stated default and add an entry to §15.
2. **Do not hardcode anything that lives in `rules.toml`.** Damage values, HP
   options, shell counts, the Dealer's item priority order, the adrenaline
   cap — all of it is loaded. A literal `2` next to the word "damage" is a
   bug.
3. **The engine is pure stdlib.** `buckshotcalc/engine/` and
   `buckshotcalc/sim/` may import only the standard library, so the solver
   stays importable and testable headless. Third-party dependencies
   (`textual`, `rich`) live only in `buckshotcalc/tui/`. Enforced by
   `tests/test_layering.py`.
4. **Build in milestone order** (§14). Do not start a milestone before its
   predecessor's acceptance criteria pass.
5. **Never leak the player's knowledge into the Dealer's decisions.** The
   Dealer knows a slot only if it resolved that slot itself
   (`GameState.dealer_knows`). This is the single easiest way to make every
   recommendation silently wrong. See `docs/dealer-knowledge.md` before
   touching `dealer.py` or the chance-node logic in `solver.py`.

Supporting conventions worth stating because the code cites them:

- `from __future__ import annotations` at the top of every module; all state
  is `@dataclass(frozen=True, slots=True)`, since states are memo keys and
  everything reachable from `GameState` must be hashable and immutable.
- Docstrings cite the spec section they implement, so a reviewer can check a
  transition against the table without reconstructing intent.
- Comments name the confidence level (`ASSUMED`, `LIKELY`, `VERIFIED`) where
  a rule is uncertain, so it is greppable.
- **No `print` in engine or sim library code.** Harnesses get a `main()`.
- `rules.toml` lives at `buckshotcalc/rules.toml` (§11) and is packaged with
  the wheel. `engine/rules.py` resolves it relative to the package; every
  other module takes a loaded `Rules` object, never a path.
- Engineering decisions with measurable tradeoffs are recorded in
  `docs/decisions-pending.md` rather than settled silently in a commit. Game
  rule uncertainty goes to §15 instead, and is resolved by editing
  `rules.toml`.

## 1. Product overview

BuckshotCalc is a real-time decision assistant for **Buckshot Roulette**. The
operator feeds it table events as they happen; it returns the action with the
highest probability of winning the current round, ranked against every
alternative, with a one-line justification.

It is an **exact game-tree solver**, not a heuristic calculator. That
distinction is the product. Any competent player can compute shell odds; the
value is in the decisions people reliably get wrong — whether spending an
information item is worth it, and whether a marginal gamble is correct given
the current health situation.

### 1.1 Locked design decisions

These are settled. Do not relitigate them during implementation.

| Area | Decision |
|---|---|
| Engine | Exact memoized expectimax over the full state space |
| Objective | Maximize `P(win the current round)`. No risk dial — health is already in the math |
| Knowledge | Full information modeling for both sides, including what the Dealer knows |
| Opponent (v1) | The Dealer's known deterministic policy, not an optimal player |
| Opponent (v2) | Unexploitable by default, with an exploit toggle |
| Interface | Python TUI (Textual), full-screen dashboard sized for a second monitor |
| Input | Single-key hotkeys, sub-second, no Enter required |
| State | Persistent across the round; every field directly editable |
| Rules | External `rules.toml`; nothing game-specific hardcoded |
| Output | Ranked actions with win % and a reason; `[a]` toggles full analysis board |
| Session | Tracks the round and the between-round item draft |
| Verification | Monte Carlo cross-check plus agreement testing against community strategy |

### 1.2 Release roadmap

- **v1 — Dealer mode.** Exact solver against the Dealer's deterministic policy.
  All base and Double or Nothing items. TUI, item-value tables, Monte Carlo
  harness.
- **v2 — Multiplayer heads-up.** CFR engine for human opponents: mixed
  strategies, information-leakage warnings.
- **v3 — Adaptive profiling and 3–4 players.** Opponent modeling from logged
  play; approximate multi-way solver.

### 1.3 Non-goals

- Reading the game's memory, screen, or process. All input is manual.
- Automating play. The operator acts; the tool advises.
- Supporting rulesets other than Buckshot Roulette.

---

## 2. Strategic foundation

Shooting **yourself** with a blank costs nothing and returns the turn to you.
The naive break-even is therefore `P(blank) >= 0.5` → shoot yourself. Every
meaningful decision is a deviation from that baseline, driven by four factors
the baseline ignores:

1. **Lethality.** A 40% live chance is unacceptable when a live shell kills you,
   and attractive when it kills them. The threshold moves with health.
2. **Turn economy.** A blank self-shot is a free action. Late in a load, chaining
   them can empty the chamber and deny the opponent a turn entirely.
3. **Item leverage.** The handsaw doubles damage; handcuffs delete a turn. Their
   value is positional and frequently exceeds the value of the shell odds.
4. **Information value.** An information item is worth using **only if the answer
   would change the action**. Otherwise it is a wasted slot.

The solver derives all four from the game tree. None are encoded as rules.

---

## 3. Game rules

Confidence levels: `VERIFIED` (multiple independent sources agree),
`LIKELY` (single credible source, no contradiction), `ASSUMED` (default chosen
by us, unconfirmed).

Primary sources:
[Ultimate Guide to Buckshot Roulette v1.2.1](https://steamcommunity.com/sharedfiles/filedetails/?id=3218902482) ·
[Dealer AI Logic](https://www.sort-the-court.com/games/buckshot-roulette) ·
[DeadPlate Dealer AI reference](https://deadplate.net/games/buckshot-roulette/) ·
[TheGamer multiplayer guide](https://www.thegamer.com/buckshot-roulette-multiplayer-modes-friends-items-guide/)

### 3.1 Round structure — `VERIFIED`

1. **Item phase.** Both players are dealt 2–5 items. Each player has **8 item
   slots**; at 8, no further items are accepted. Skipped if no items are dealt.
2. **Health phase.** On a *new round only*, max health is set to **2, 3, or 4**,
   always equal for both players. Health resets here.
3. **Loading phase.** **2–8** shells are revealed to both players, then loaded in
   a randomized order. Always at least one live and at least one blank.
   - Even total → equal live and blank.
   - Odd total → exactly one more of one type than the other, and it is
     always **blank**: `live = max(1, total / 2)`, `blank = total - live`
     (`RoundManager.gd:148-150`, `GenerateRandomBatches`, run for Double or
     Nothing at `RoundManager.gd:161`; `rules.toml` `shells.odd_total_extra_shell`).
     `VERIFIED`; an earlier draft split each odd total 50/50.
4. **Main phase.** The player always moves first. On a turn: use any number of
   items, then shoot. Shooting **yourself with a blank returns the turn to
   you**, repeatable indefinitely. Shooting yourself with a live, or shooting
   the opponent at all, ends the turn.
5. **Reload.** If the shotgun empties with both alive, control returns to the
   item phase and then loading — **the health phase is skipped, so health
   carries over**. If either player reaches 0 HP, the round ends.

Campaign: defeat the Dealer in 3 consecutive rounds. In Double or Nothing,
reaching 0 HP ends the entire run.

**Consequence for the solver:** because health resets each round but carries
across a mid-round reload, `P(win the round)` is the correct objective, and an
emptied chamber is *not* a terminal node. See §7.4.

### 3.2 Items

| Item | Effect | Confidence | Mode |
|---|---|---|---|
| Cigarettes | +1 HP, capped at max. May be used at max HP purely to consume the slot | `VERIFIED` | base |
| Handcuffs | Opponent skips their next turn; the cuff **stays on through the bonus turn** and clears at the following turn pass (`RoundManager.gd:308-326`; the Dealer cannot re-cuff then, `DealerIntelligence.gd:177`). Cannot be applied to an already-cuffed opponent. All cuffs clear at end of round | `VERIFIED` | base |
| Beer | Ejects the chambered shell, revealing it as it ejects | `VERIFIED` | base |
| Handsaw | Doubles the damage of the chambered live round (1 → 2). **Reverts once the chambered shell is fired; ejecting it with Beer does not revert it** | `VERIFIED` (`SegmentManager.gd:14-17`, `RoundManager.gd:264-273`) | base |
| Magnifying Glass | Reveals the chambered shell | `VERIFIED` | base |
| Adrenaline | Steal one opponent item and use it immediately. Cannot steal Adrenaline. Expires unused after a few seconds | `VERIFIED` | DoN |
| Expired Medicine | 50/50: **+2 HP** or **−1 HP** | `VERIFIED` | DoN |
| Burner Phone | Reveals one **future** shell — never the chambered one. Stacks | `VERIFIED` | DoN |
| Inverter | Flips the chambered shell: live ↔ blank | `VERIFIED` | DoN |
| Remote | Reverses turn order. Multiplayer only, **3+ players only** | `VERIFIED` | MP |

**Two corrections to earlier drafts, both now verified:**

- **The handsaw does NOT persist across turns, but it survives Beer.** It
  reverts only through `RoundManager.EndTurn` -> `SegmentManager.GrowBarrel`
  (`SegmentManager.gd:14-17`; `EndTurn` at `RoundManager.gd:264-273`), which
  every shot calls (`ShotgunShooting.gd:192`, `DealerIntelligence.gd:348`).
  The Beer branch (`ItemInteraction.gd:130-141`) never touches
  `barrelSawedOff`, so **saw then beer keeps the saw** for the next shot of
  the same turn (`VERIFIED`; this corrects an earlier draft that said it
  wasted the saw). The one exception is Beer ejecting the *last* shell, which
  calls `StartRound(true)` directly and skips `EndTurn`: see §15.18.
- **Handcuffs clear at the start of every load** (observed; stronger
  than, and subsuming, "end of round" — a reload is a fresh load, see §15.12),
  and cannot be stacked on an already-cuffed opponent (operator-confirmed).

**Burner Phone indices are relative.** The phone reports a shell *N positions
from now*, not an absolute slot. Ejecting a shell with beer shifts the index —
the knowledge persists, the position renumbers. The state model in §5 handles
this correctly because slots are stored as a sequence and ejection pops the
head, renumbering the remainder automatically. `LIKELY`.

**Multiplayer item set.** Expired Medicine is **vaulted** in multiplayer;
Remote is added but requires 3+ players. Heads-up multiplayer (v2) therefore
uses the base five plus Adrenaline, Burner Phone, and Inverter. `LIKELY`.

### 3.3 The Dealer's policy — `VERIFIED`

The Dealer is deterministic — a flowchart, not a strategist. v1 solves against
this **known policy**, which is both simpler and strictly more accurate than
assuming an optimal opponent.

**What the Dealer knows:**

- It does **not** cheat and does **not** see the shell order.
- It knows the chambered shell if: it used a Magnifying Glass, **only one shell
  remains** (both modes, unconditional), or (**Double or Nothing only**) it
  deduced the shell via general count-closure over public totals — this is
  strictly more than "via Burner Phone": any exhaustion of one shell type in
  the public pool closes it, whether or not a phone was involved.
- It does **not** learn anything from *your* item use. It will shoot you with a
  blank your phone revealed, and shoot itself with a live one.

**Shooting decision** — the "majority rule" branch below is **also Double or
Nothing only**, `VERIFIED` by observation (the endless-mode flag).
In the base campaign, an unknown chambered shell is always the flat 50/50
coin flip, regardless of the live/blank split:

```
if knows_chambered_shell:
    LIVE  -> shoot PLAYER
    BLANK -> shoot SELF
elif endless:                          # "majority rule" -- DoN only
    live > blank -> shoot PLAYER
    blank > live -> shoot SELF
    live == blank -> uniform 50/50 coin flip
else:                                  # base campaign: count-blind
    uniform 50/50 coin flip
```

**Item usage — each condition is an IF AND ONLY IF:**

| Item | Condition |
|---|---|
| Handcuffs | **Always**, whenever held, the player is not already cuffed, **and** more than one shell remains (`VERIFIED`, §15.17) |
| Cigarettes | Below max HP |
| Expired Medicine | Below max HP, HP ≥ 2 (never risks killing itself), **and** it holds no cigarettes (`VERIFIED`, §15.17) |
| Handsaw | It intends to shoot the player |
| Beer | (It knows the shell is blank, **or** it does not know the shell is live) **and** more than one shell remains (`VERIFIED`, §15.17). After a Beer on a *known blank* the Dealer's shot target stays "self" (see §15.19) |
| Inverter | It **knows** the chambered shell is blank (flipping it live to shoot you) |
| Adrenaline | The player holds an item it wants **and** it does not already hold that item |
| Magnifying Glass | The chambered shell is unknown **and** more than one shell remains — `VERIFIED`, see §15.1 |
| Burner Phone | More than two shells remain (`size > 2`) — `VERIFIED`, see §15.8. Unrelated to whether any future slot is resolved |

**Exploitable consequences.** These are strategy checks: a correct solver should
discover them unprompted, and their absence from its output indicates a bug.

- If more blanks than lives remain, the Dealer will shoot itself. Do not waste
  handcuffs — let its own policy cost it the turn.
- If the Dealer ejects a live shell with beer, it did not know the shell was
  live. Free information about its knowledge state.
- If the Dealer shoots you with a blank after sawing, it did not know either.
- If the Dealer holds Adrenaline, spend your own dangerous items first to deny
  the steal.
- Beer in the Dealer's hands usually **helps you**: its ejections reveal shells
  and shorten the round, returning first-move advantage to you sooner.

### 3.4 Priority ordering — `VERIFIED` mechanism, `ACCEPTED APPROXIMATION` in v1

Observation settles what was previously `ASSUMED`, and settles it in a way
our model cannot represent exactly.

The Dealer does not evaluate its items against a fixed global priority. It
walks **its own item rack in the order the items were dealt to it**, and
fires the first item whose own condition is satisfied. Each rack position
holds one item, so at most one condition is tested per position: the
evaluation is a type switch over that position's item, not a priority list.
Holding `[cigarettes, glass]` it uses the cigarettes; holding
`[glass, cigarettes]` it uses the glass — even though both items' conditions
are identical in either case.

This is not the fixed, global priority order §3.4 previously assumed — it is
per-Dealer, per-round state (rack order from the deal), which `GameState`
does not carry. Exactly reproducing it needs item acquisition order modelled
as Dealer state, which is a real modelling cost (see
`docs/decisions-pending.md`'s entry on it) that has not been paid for v1.

**v1's decision:** keep the fixed-list approximation below, config-driven via
`rules.toml`'s `dealer.item_priority`, and document it as a **known,
deliberate approximation** rather than an open question — this is no longer
"we don't know the real order," it is "we know the real mechanism and have
chosen not to model it yet."

```
handcuffs > cigarettes > expired_medicine > magnifying_glass
          > burner_phone > beer > adrenaline > inverter > handsaw > shoot
```

Rationale for the chosen fixed order (ours, not the game's): healing and
control precede information, information precedes shell manipulation, and the
handsaw resolves last because it depends on the shooting decision that all
prior steps inform.

---

## 4. Definitions

| Term | Meaning |
|---|---|
| **Chamber** | The ordered sequence of shells remaining, index 0 = about to fire |
| **Slot** | One position in the chamber |
| **Resolved** | A slot whose type is known to us (via glass, phone, beer, inverter, or deduction) |
| **Pool** | The multiset of unresolved shells, uniformly distributed over unresolved slots |
| **Load** | One filling of the shotgun; a round may contain several |
| **Round** | Play from a health reset until one player reaches 0 HP |
| **Line** | A sequence of actions within one turn, ending in a shot |

---

## 5. State model

Correct representation of **partial knowledge** is the core of the design. Get
this wrong and every downstream number is wrong.

```python
class Shell(IntEnum):
    BLANK = 0
    LIVE  = 1

@dataclass(frozen=True, slots=True)
class ChamberState:
    slots:         tuple[Shell | None, ...]  # index 0 = chambered; None = unresolved
    unknown_live:  int
    unknown_blank: int
```

**Invariant:** `slots.count(None) == unknown_live + unknown_blank`.
Every unresolved slot is equally likely to hold any unresolved shell.

```python
def p_live(c: ChamberState) -> float:
    if c.slots[0] is not None:
        return float(c.slots[0] == Shell.LIVE)
    total = c.unknown_live + c.unknown_blank
    return c.unknown_live / total
```

### 5.1 The unifying mechanism

**Every information event is a chance node that resolves one slot out of the
pool.** This single mechanism covers every information item:

| Item | Resolution |
|---|---|
| Magnifying Glass | Chance node on slot 0. LIVE with `p = unknown_live/total`, else BLANK. Pool decrements for the resolved type |
| Burner Phone (player's) | Reveals slot `i` drawn uniformly from `1..len-1`, then shifted down by one when `i >= burner_phone.player_index_decrement_from` (7), so with 8 shells slot 6 has weight 2/7 and slot 7 never. `VERIFIED`, `BurnerPhone.gd:14-16`. A draw on an already-resolved slot is a no-op branch. The Dealer's phone is uniform in the game (`DealerIntelligence.gd:187-190`) and is modelled in `dealer.py` |
| Beer | Resolves slot 0 (it is revealed as it ejects), then pops it |
| Inverter | See §5.2 |

### 5.2 The Inverter — the subtle case

`VERIFIED` (`ItemInteraction.gd:165-170`, `DealerIntelligence.gd:195-200`): the
Inverter flips `sequenceArray[0]` and shows nothing. **Nobody learns a shell by
inverting it.** Inverting an already-resolved shell is a plain flip with no
pool change. Inverting an **unresolved** shell is an *unseen* flip:

```
ChamberState.inverted0 = not inverted0     # no chance node, pool untouched
p_live(slot 0)         = unknown_blank / total
see X at slot 0        -> slot 0 = X, the pool loses one not-X (the original)
two Inverters          -> inverted0 back to False: they cancel
```

The pool keeps counting slot 0's *original* shell, which is still exchangeable
with every other unresolved slot, so the belief is exact with one bit.

**This is why a counts-only model is insufficient.** After an unseen flip the
chambered shell and the rest of the chamber are correlated (1L1B inverted means
both shells match), which `(live, blank)` counts cannot express.

> **Corrected 2026-10-26.** Earlier drafts made this a chance node that
> *resolved* slot 0 for the inverting seat. That handed the player the shell's
> value for free: two Inverters in a row acted as a Magnifying Glass, and
> Inverter lines read up to 33 points too high (0.6667 -> 1.0000 at 1 HP each).

At a Dealer node an `inverted0` slot 0 is branched before the Dealer acts, like
the lazy branch of `docs/dealer-knowledge.md`: the Dealer counts the true
shells (`FigureOutShell`, `DealerIntelligence.gd:282-303`), and its turn always
ends by firing or ejecting slot 0 in front of us, so nothing is fused.

### 5.3 Full game state

```python
@dataclass(frozen=True, slots=True)
class GameState:
    chamber:      ChamberState
    hp:           tuple[int, int]        # (player, dealer)
    max_hp:       int
    items:        tuple[ItemCounts, ItemCounts]   # <= 8 total each
    sawed:        bool                   # chambered shell deals 2 damage
    cuffed:       tuple[int, int]        # 0 free, 1 skips next turn, 2 skip spent (clears at next pass)
    turn:         Player
    dealer_knows: frozenset[int]         # slot indices the Dealer has resolved
    items_used_this_turn: int            # guards the Adrenaline chain, see §7.5
```

All fields are hashable and immutable; the state is its own memoization key.
`ItemCounts` is a frozen count vector over item types, **not** a list — item
order is irrelevant and treating it as ordered would explode the state space.

**Canonicalization is mandatory.** Before hashing, reduce to a canonical form:
if no slot is resolved, `slots` is fully determined by its length. Failing to
canonicalize multiplies the memo table for no gain.

---

## 6. Action space

Legal actions at a player node:

1. `SHOOT_SELF`
2. `SHOOT_OPPONENT`
3. `USE(item)` for each item type held with count > 0 and its precondition met

### 6.1 Transition semantics

Implement exactly. Ambiguity here is the second most likely source of bugs.

| Action | Effect |
|---|---|
| `SHOOT_SELF` | Chance node on slot 0. **BLANK** → pop slot, `sawed = False`, **turn is retained**. **LIVE** → pop slot, damage self (2 if sawed else 1), `sawed = False`, turn passes |
| `SHOOT_OPPONENT` | Chance node on slot 0. Damage opponent only if LIVE (2 if sawed else 1). Pop slot, `sawed = False`, **turn passes regardless of outcome** |
| `USE(cigarettes)` | `hp = min(hp + 1, max_hp)`. Legal at max HP (consumes the slot with no effect) |
| `USE(handcuffs)` | Precondition: opponent not already cuffed. Sets opponent cuffed |
| `USE(beer)` | Resolve slot 0 (chance node), pop it. `sawed` is unchanged (`beer.clears_sawed = false`). Turn is retained |
| `USE(handsaw)` | `sawed = True`. Precondition: not already sawed |
| `USE(magnifying_glass)` | Resolve slot 0 (chance node). Turn retained |
| `USE(burner_phone)` | Resolve a uniformly random unresolved slot with index > 0. No-op if none exists |
| `USE(inverter)` | Per §5.2 |
| `USE(expired_medicine)` | Chance node: 50% `hp = min(hp+2, max_hp)`, 50% `hp -= 1`. **May reduce HP to 0 and lose the round** |
| `USE(adrenaline)` | Precondition: opponent holds ≥1 non-Adrenaline item. Branches over each stealable item: transfer it and immediately apply its `USE` |

**Turn-end rule:** a turn ends only on `SHOOT_OPPONENT`, or `SHOOT_SELF` with a
live shell. Every item use retains the turn. When a turn passes to a cuffed
player (cuff = 1), set the cuff to 2 (spent) and pass the turn back **without**
them acting; the cuff still blocks a re-cuff during that bonus turn. When the turn
next passes to a player at cuff = 2, clear it and let them act (the game's
"break free"; `RoundManager.gd:308-326`, same for the Dealer at `:278-289` and
`DealerIntelligence.gd:39-56`). Reloads clear both (`RemoveAllCuffsRoutine`,
`RoundManager.gd:200`).

**Empty chamber:** if the chamber empties with both players alive, the load
ends. See §7.4.

---

## 7. Solver

### 7.1 Core algorithm

Memoized expectimax returning `P(player wins the round)`.

```python
@lru_cache(maxsize=None)
def value(state: GameState) -> float:
    if state.hp[DEALER] <= 0: return 1.0
    if state.hp[PLAYER] <= 0: return 0.0
    if len(state.chamber.slots) == 0: return reload_value(state)

    if state.turn == PLAYER:
        return max(value_of(state, a) for a in legal_actions(state))
    else:
        return dealer_node(state)      # policy-driven, see 7.3
```

Chance nodes take the probability-weighted average of their branches.

The recommendation surfaced to the operator is the **argmax over the root's
children**, with every child's value retained for the ranked display.

### 7.2 Why max, not minimax

Against the Dealer there is no adversary to minimize over: the Dealer's action
is **determined by its policy**, not chosen against us. Dealer nodes are
therefore policy-evaluation nodes, not min nodes. Implementing them as min nodes
would produce systematically pessimistic values and, worse, advice that misses
the exploits in §3.3.

### 7.3 Dealer nodes

Apply §3.3 in the configured priority order. Where the Dealer's behavior depends
on knowledge it may or may not hold, branch as a chance node weighted by our
belief about `dealer_knows`.

The Dealer's knowledge is tracked separately from ours: it knows a slot only
if it resolved that slot itself. **Never leak our knowledge into its decisions**
— that error would make the Dealer look far stronger than it is and drag every
recommendation toward excessive caution.

### 7.4 Reload value

An emptied chamber is not terminal: the round continues with a fresh load, fresh
items, and **carried-over health**.

Compute `V_reload(hp_player, hp_dealer, max_hp)` by fixed-point iteration:

1. Initialize `V` with a health-ratio heuristic.
2. For each `(hp_player, hp_dealer, max_hp)`, enumerate shell configurations per
   §3.1 (uniform over legal totals), sample item draws, and solve each load
   using the current `V` for its own terminal reloads.
3. Average the results, weighted by configuration probability.
4. Repeat until `max |ΔV| < 1e-6`. Converges quickly — the table is small
   (≤ 4 × 4 × 3 entries).

Precompute once, cache to disk keyed by a hash of `rules.toml`, invalidate when
the rules change.

**This is the least certain component of the design.** It must be validated
against Monte Carlo (§12) before shipping, and the fallback if convergence
misbehaves is a fixed table of empirically measured values.

### 7.5 Performance

Branching is small (≤8 shells, ≤10 item types) and depth is bounded by shells
plus item uses. Lazy memoized search from the live position should stay well
inside the 16 ms redraw budget.

**Known worst case: Adrenaline.** It lets one turn chain into a long sequence of
item uses, including stealing an Adrenaline-adjacent item that enables more
uses. Mitigation: `items_used_this_turn` is capped (default 6, in `rules.toml`).
When the cap binds, the UI must say so in yellow — a silently truncated search
that presents itself as exact is worse than no tool.

Additional measures: canonicalize states before hashing (§5.3); cache across
keypresses, since consecutive positions share most of their subtree; if a
position ever exceeds budget, return the best value found and mark it
provisional rather than blocking the UI.

### 7.6 Multiplayer (v2)

Against a human, both sides hold private information, so no single action is
optimal — the solution is a **mixed strategy over information sets**. Use
external-sampling CFR over the same state model.

Output becomes a distribution ("shoot self 70% / shoot them 30%"), with the tool
sampling for the operator, plus a readability warning explaining what the mix
protects. Iteration budget is tuned to hold interactive latency; report
convergence (exploitability) in the analysis board so the operator knows how
trustworthy a given position's mix is.

Two modes:
- **SOLID** (default) — unexploitable; assumes a perfect opponent.
- **EXPLOIT** — best-responds to a specified opponent policy. v3 estimates that
  policy from logged play (see §13).

### 7.7 Deferred performance work — the reload precompute

`V_reload`'s fixed point (§7.4) is the only part of v1 that is not comfortably
fast, and the constraint is **memory, not CPU**. Measured against the shipped
defaults (`reload_item_draw_samples = 64`, `shells.max_total = 8`):

| Measurement | Value |
|---|---|
| One table key, 64 samples, one sweep | 39 s |
| Search memo for that single key | ~869,000 entries |
| Full sweep, all 29 keys | ~19 min |
| Peak memo, 4 keys sharing one memo | 2.09 M entries |
| Extrapolated peak, 29 keys sharing one memo | ~15 M entries |

That last row is why full-scale runs die rather than merely take a long time.
Note also the accuracy floor: at 64 samples the table's own standard error is
**±0.0067**, which consumes two thirds of §12.1's ±0.01 acceptance budget
before the search contributes anything. Reaching ±0.005 needs ~113 samples,
i.e. ~34 min/sweep — so the cost and the accuracy dials are coupled and
neither can be set without the other.

**Status: items 1 and 2 have shipped (M8.5); item 3 has not.** The table
above is the *baseline* they were measured against, kept as the before-half
of the comparison. A full 29-key sweep now completes rather than dying on
memory, which is what unblocks §12.1 (see `docs/decisions-pending.md` item
3). The accuracy floor in the note above is unchanged — that is a sampling
property, not a performance one, and §12.1's budget still has to absorb it.

Three accelerations, **not alternatives** — they are independent layers and
compose, and the ordering below is by reward per unit of effort:

1. **Parallelize the sweep across table keys.** The keys within a sweep are
   independent by construction: Jacobi iteration already reads a frozen
   snapshot of the previous `V`, so no key's result feeds another's. Farming
   them to `multiprocessing` workers gives close to a core-count speedup *and*
   bounds memory for free, since each worker holds only its own key's memo
   (~869 K entries) instead of the union. Stdlib, and no change to the
   recursion.

   **Shipped (M8.5).** Worker count is `solver.reload_workers` in
   `rules.toml`: `-1` = auto (every visible core, the shipped default), `0`
   or `1` = serial, `n` = exactly `n`. The sentinel exists because TOML has
   no null and a literal core count in a committed config would be a
   machine-specific constant. Because the pool uses the "spawn" start
   method, **any caller of `Solver.reload_value` must be import-safe** — a
   script without an `if __name__ == "__main__":` guard re-enters the build
   in every worker and spawns recursively. Both shipped harnesses are
   guarded. The independence claim that justifies the whole item is asserted
   directly, not argued: `test_reload_table_parallel_matches_serial` requires
   the serial and parallel tables to be bit-for-bit equal.
2. **Pack the memo key into an integer.** The key is currently a whole frozen
   `GameState` — costly to hash and costly to retain. The state is small
   enough to bit-pack (two bits per chamber slot, both HPs, ten item counts,
   the flags), turning the memo into `dict[int, float]`. Expect a large
   constant-factor cut in both memory and hashing. Pure Python; it changes
   only how the memo is keyed, never what a state *is*, so §5.3's
   canonicalization remains the thing that defines state identity.

   **Shipped (M8.5)** as `engine/memo_key.py`. Injectivity is property-tested
   in `tests/test_memo_key.py`, and was additionally checked against a live
   reload build (4,867 distinct packed keys, zero collisions) — a lossy pack
   would return one state's value for another, which no test of the *solver*
   would catch.
3. **Run the precompute under PyPy.** This profile — recursive, dict-heavy,
   pointer-chasing — is close to PyPy's best case; the estimate here was
   5–15× for no code change.

   **Measured: 2.5×, not 5–15×.** Same build (Double or Nothing, 29 keys, 4
   samples, 16 workers), CPython 3.13 vs PyPy 3.11.15/7.3.23: 78 s/sweep
   against 31.5 s/sweep, 12 sweeps either way, and *bit-identical residuals
   at every sweep* — so this is a pure speedup, not a different answer. The
   original range was optimistic, likely because the work is already spread
   across 16 processes, so per-process JIT warmup is paid 16 times over a
   sweep that only lasts ~30 s. Still the single largest available win, and
   still no code change. Peak RSS 334 MB. It applies only to the offline precompute, whose output is a cached
   table (§7.4); the interactive TUI path stays on CPython, so Textual is
   unaffected. Requires PyPy ≥ 3.11 for `tomllib`, per §11.

Together these should take the precompute to a few minutes per sweep with
bounded memory, which is very likely enough: this is a one-time cost whose
result lands in the fingerprint-keyed disk cache.

**Measured end to end (M8.5 + progress instrumentation).** The sweep count
was the missing quantity in every estimate above — it is now known, because
the build reports it: the residual falls by a roughly constant factor per
sweep (linear convergence, as Jacobi on a contraction should), and **12
sweeps** reach `1e-6` for Double or Nothing. At 4 samples / 16 workers that
is 15.6 min under CPython and 6.5 min under PyPy. Scaling the per-sweep cost
by the sample count (the item-draw loop is linear in it) puts the shipped
64-sample DoN build at roughly **4.2 h under CPython, 1.7 h under PyPy** —
the first time this number has existed rather than being a range.

**A native (Rust/PyO3) engine core is deliberately *not* on this list.** It
would be the largest single win — a bit-packed `HashMap<u64, f32>` would erase
the memory problem outright — but it contradicts the pure-stdlib engine that
makes this codebase testable headless, and it puts a build toolchain in the
wheel. If it is ever revisited, it must be scoped as a **replaceable
accelerator behind the existing API**, with the Python engine retained as the
reference implementation and the test suite asserting both backends return
identical values. A native core that is merely trusted, rather than checked
against an oracle, reintroduces exactly the failure mode §12 exists to
prevent.

None of this is a rules change. Every item here is solver tuning (§10's
`[solver]` table is explicitly "ours, not the game's"), so none of it touches
`rules.toml`'s game constants or the open questions in §15.

---

## 8. TUI specification

> **Amendment (2026-10-25): watch mode.** While the live bridge feeds events, the
> TUI shows a read-only **watch view** (`tui/watch.py`) instead of the entry
> dashboard below. It has a hero (win %, best move, why), other moves, plan, racks,
> the shell strip and recent events. The screen updates when the game shows an
> event, using the per-event reveal delays in `tui/timing.py`, not when the event
> arrives. It animates changes (`tui/anim.py`). Palette, background (transparent by
> default, solid optional), number animation, damage looks, motion and reveal scale
> are user settings (`ctrl+o`, saved to `tui.toml`). The colour table below is the
> entry dashboard's. Watch mode uses the CRT palettes in `theme.py`, and the same
> rule holds there: colour is never the only carrier of meaning. `ctrl+e` switches
> to the entry layout.

Built for a **second monitor**: everything visible simultaneously, no scrolling,
no drill-down. One glance answers "what do I do"; a second answers "why".

Colour is the fast-read layer and is **never the sole carrier of meaning** —
every coded element also carries a text label, both for scanability and for
colourblind use.

| Colour | Meaning |
|---|---|
| Red | Live shells, danger, lethal threat to the operator |
| Blue / cyan | Blanks, safety |
| Green | The recommended action |
| Dim grey | Ranked alternatives |
| Yellow | Warnings, uncertainty, search cap reached |

**Layout — amended 2026-09-05.** The original mock (kept below) put the
recommendation in the middle of a single column and hid the analysis board and
the key list behind toggles. The shipped layout is a banner over three columns,
sized for a wide monitor, with nothing behind a toggle at all:

```
╭─ ROUND 3 ─────────────────────────────────────────────────────────────────────────────╮
│              ◀◀◀   YOUR TURN — the gun is in your hands   ▶▶▶                         │
│   ┏━┓ ┃  ┏━━     CHANCE YOU WIN THIS ROUND                                            │
│   ┗━┫ ┃  ┣━┓  %  ▶▶  SHOOT YOURSELF                                                   │
│   ┗━┛ ┃▪ ┗━┛     why: the shell in the gun is a BLANK — shooting yourself costs       │
│                       nothing and you keep the gun.                                   │
╰───────────────────────────────────────────────────────────────────────────────────────╯
╭─ DEALER ──────────────╮ ╭─ ITEMS ───────────────────╮ ╭─ WHAT ELSE YOU COULD DO ─────╮
│ HEALTH ♥ ♥ ♥ ♡  3/4   │ │              YOU  DEALER  │ │ ▶ SHOOT YOURSELF  91.6% ████ │
│ STATUS ⛓ CUFFED       │ │ [c] cigarettes ●●    ·    │ │   USE THE SAW     88.2% ███░ │
│ KNOWS  shells 1       │ │ [h] handcuffs   ·    ●    │ ╰──────────────────────────────╯
╰───────────────────────╯ │ [b] beer        ●    ·    │ ╭─ WHAT HAS HAPPENED ──────────╮
╭─ THE GUN ─────────────╮ │ [s] saw         ·    ·    │ │ · you used the magnifier     │
│ 3 LIVE · 5 BLANK      │ │ [m] magnifier  ●●    ●    │ │ ▸ the dealer shot you — LIVE │
│ ┌────┐┌────┐┌────┐    │ │ …                         │ ╰──────────────────────────────╯
│ │▸1  ││ 2  ││ 3  │    │ ╰───────────────────────────╯ ╭─ KEYS ───────────────────────╮
│ │████││██░░││░░░░│    │ ╭─ NEW ROUND ───────────────╮ │ every binding, permanently   │
│ │LIVE││ 40%││BLNK│    │ │ LIVE ◂3▸ BLANK ◂5▸ HP ◂4▸ │ │ on screen — see §9           │
│ └────┘└────┘└────┘    │ ╰───────────────────────────╯ ╰──────────────────────────────╯
╰───────────────────────╯
▸ ready
```

<details>
<summary>Superseded original mock (pre-2026-09-05)</summary>

```
┌─ BUCKSHOTCALC · GAMBLE LIMITED LTD ──── ROUND 2 · MAX HP 4 · DEALER ─┐
│                                                                       │
│  CHAMBER   ● ● ○ ? ? ?                  LIVE 3     BLANK 3            │
│            ↑chambered                                                 │
│                                                                       │
│  P(LIVE)  ██████████░░░░░  66.7%           P(BLANK)  33.3%            │
│                                                                       │
├─ YOU ───────── HP ███░ 3/4 ─┬─ DEALER ────── HP ████ 4/4 ────────────┤
│  saw ×1  cuffs ×1  glass ×2 │  beer ×1  cigs ×2  adren ×1            │
│  ⚑ SAWED OFF                │  ⚑ CUFFED                              │
├─────────────────────────────┴─────────────────────────────────────────┤
│                                                                       │
│   ▶  CUFFS → SAW → SHOOT DEALER                             71.4%     │
│      saw makes 2 damage lethal; cuffs denies the reply turn           │
│                                                                       │
│      SAW → SHOOT DEALER                                     62.9%     │
│      SHOOT SELF                                             58.1%     │
│      SHOOT DEALER                                           51.2%     │
│      USE GLASS                                              49.0%  ✗  │
│                                                                       │
├───────────────────────────────────────────────────────────────────────┤
│ [l] live  [b] blank  [s] self  [d] dealer  [1-8] item                 │
│ [u] undo  [n] new load  [r] new round  [e] edit  [a] analysis         │
└───────────────────────────────────────────────────────────────────────┘
```

</details>

**Display requirements:**

- Alternatives always show their win %, because **the gap matters more than the
  rank**. 71% vs 70% means either is fine; 71% vs 40% means do not improvise.
- Mark strictly wasted actions with `✗` (e.g. an information item whose answer
  cannot change the decision).
- Show the chamber as discrete slots, so known future shells from a phone are
  visible in place. Amended 2026-09-05: each slot is a **card carrying its own
  chance of firing** — `LIVE` / `BLNK` in words when resolved, a percentage and
  a bar when not — which reads faster than `● ○ ?` and keeps the glyphs from
  being the only thing distinguishing a live slot from a blank one.
- Status flags (`SAWED OFF`, `CUFFED`) are always rendered when active.
- The analysis board's contents are **no longer a toggle** (amended
  2026-09-05): per-slot probabilities are the gun panel's slot cards, per-item
  valuations are the `USE …` rows of the alternatives panel, and the search
  diagnostics (nodes evaluated, cap reached) are a dim line beneath them. A
  toggle contradicted §8's own opening requirement — everything visible
  simultaneously, no drill-down — and cost the letter `a`, which items need.
  CFR convergence joins that line in v2.
- Whose turn it is is stated in words across the full width of the banner, and
  the recommendation carries a plain-language *why* line under it.
- Items the mover holds but that could not change anything right now (a saw on
  an already-sawed gun, cigarettes at full health) are **dimmed, never
  hidden**: the action stays legal and reachable, the keystroke stays in the
  same place, and the operator can see it would be wasted.
- Nothing may paint a background colour — the operator's terminal is
  translucent. Emphasis is weight, glyphs and borders.

---

## 9. Input model

**Amended 2026-09-05** by the operator's redesign brief, which supersedes the
original key table below it. The rule that produced the amendment: *one key,
one meaning.* The first table shipped a bare letter that meant "use the item in
that slot" or "declare it held" depending on the rack, and `d` meant both "shot
the dealer" and "the dealer's side"; both were the cause of the mis-keyed
events §9 says are the failure mode that kills a tool like this.

| Key | Action |
|---|---|
| `↑` then `←`/`→` | The shot was at yourself — and it was a blank / a live shell |
| `↓` then `←`/`→` | The shot was at the other one — blank / live |
| *letter* | You have one of that item (see `tui/analysis.PREFERRED_KEYS`) |
| SHIFT + *letter* | The dealer has one of that item |
| `space` then *letter* | That item was used, by whoever is moving |
| `-` then *letter* | Take one of that item away |
| `tab` | Focus the inline NEW ROUND steppers; `←`/`→` change, `tab` cycles |
| `enter` | Start a round with those numbers — health resets |
| `ctrl+l` | The gun was reloaded mid-round — health and items carry |
| `ctrl+z` | Undo (unbounded history stack); the log says what it undid |
| `esc` | Back out of the question on screen |
| `ctrl+t` | Build the reload table in the background, or stop that build (opt-in, never automatic; `docs/decisions-pending.md` item 5) |
| `ctrl+q` | Quit |

Items own every bare letter, which is what allows the letters to be mnemonic
(`b` beer, `s` saw, `p` phone). Nothing else may bind one. The arrow keys are
shared between shot entry and the NEW ROUND row; exactly one of the two owns
them at a time, the setup row owns them only while focused, and the focused
state is drawn on the panel.

There is **no help screen and no `[e]` edit grammar**: every binding is printed
permanently on the dashboard (§8), and item counts, which the edit grammar
mostly existed to fix, are now a keystroke each in either direction. The
remaining `Session.edit_*` methods stay on the API for tests and for a future
desync-recovery surface.

**Undo is unbounded and every field is directly editable.** The failure mode
that kills a tool like this is a single mis-keyed event silently poisoning every
subsequent recommendation, with no way back. Recovery must be trivial.

Every keypress applies immediately with no confirmation. Ambiguous keys are
resolved by a modal prefix (`space`, `-`) shown on the question line, never by
a silent state-dependent reinterpretation.

<details>
<summary>Superseded original key table (pre-2026-09-05)</summary>

| Key | Action |
|---|---|
| `l` / `b` | A live / blank shell was fired |
| `s` / `d` | ...at self / at the dealer |
| `1`–`8` | Use the item in that slot |
| `g` | Record a glass result, then `l` / `b` |
| `p` | Record a phone result: slot index, then `l` / `b` |
| `u` | Undo (unbounded history stack) |
| `n` | New load — same round, health carries |
| `r` | New round — health resets |
| `e` | Edit any field directly (desync recovery) |
| `a` | Toggle the analysis board |
| `q` | Quit |

</details>

---

## 10. `rules.toml`

Every game-dependent value lives here with a source note and confidence level,
so a patch or a research error is a one-line fix rather than an engine change —
and so the assumptions stay auditable. **The solver's output is only ever as
correct as this file.**

See the checked-in `rules.toml` for the authoritative version.

---

## 11. Repository layout

```
buckshotcalc/
  engine/
    state.py       GameState, ChamberState, canonicalization, hashing
    rules.py       rules.toml loader with schema validation
    actions.py     legal action generation and transitions (§6)
    solver.py      memoized expectimax, reload value table (§7)
    dealer.py      the Dealer's deterministic policy (§3.3)
    memo_key.py    bit-packed memo keys for the precompute (§7.7 item 2)
    cfr.py         (v2) multiplayer mixed-strategy solver
  tui/
    app.py         Textual app, keybinds, state synchronization
    panels.py      chamber, players, recommendation, analysis board
    session.py     live GameState, §9 event application, undo (stdlib only)
    analysis.py    action labels and item valuations (stdlib only)
    theme.py       colour palette and branding
  sim/
    montecarlo.py  simulation harness (§12.1)
    corpus.py      known-position agreement tests (§12.2)
    tables.py      item-value reference table generation
    reload_bench.py  reload precompute benchmark harness (§7.7)
  rules.toml
tests/
docs/
pyproject.toml
```

**Dependencies:** `textual`, `rich`, stdlib `tomllib`. Python ≥ 3.11. `pytest`
for tests. The engine itself is pure stdlib and must remain importable without
the TUI — this keeps it testable and usable headless.

---

## 12. Verification

A wrong solver looks exactly as confident as a correct one. Correctness is
therefore established from two independent directions, and **neither is
optional**.

### 12.1 Monte Carlo cross-check

Simulate the position hundreds of thousands of times under the solver's own
policy and the Dealer's policy; confirm the empirical win rate matches the
predicted value within statistical noise. Catches sign errors, incorrect
recursion, mis-modeled transitions — anything where the math and the simulation
disagree.

**Acceptance:** for 100 randomly generated positions, `|predicted − empirical| <
0.01` at 100k trials each.

### 12.2 Agreement testing

A corpus of positions with established community answers. Report the agreement
rate; **every disagreement is investigated by hand** — it is either a solver bug
or a genuine improvement, and both matter.

The §3.3 exploits are mandatory corpus entries. The solver must independently
discover:
- Not spending handcuffs when the Dealer's own policy will make it shoot itself.
- Not spending an information item whose answer cannot change the action.
- Sawing only when the extra damage is lethal or otherwise decisive.

**Acceptance:** ≥90% agreement, with every remaining disagreement documented
and explained.

### 12.3 Unit tests

Exact hand-computed values for small positions: `L1 B0` (guaranteed live),
`L0 B1` (guaranteed blank, free turn), `L1 B1` at 1 HP, and every item
transition in §6.1 including the saw+beer keeps-the-saw case and the inverter chance
node in §5.2.

---

## 13. Session logging (v3 prerequisite)

Adaptive profiling requires logged play. Record every round: position, action
taken, solver's recommendation, and outcome.

The constraint is **sample size, not code**. An opponent yields roughly 10–30
decisions per session — enough to estimate 3–5 behavioral parameters with strong
priors shrinking toward optimal play, and nowhere near enough for anything
richer. Over-parameterizing will overfit and produce advice worse than the
unexploitable baseline. Cap the model deliberately.

Logging also enables replay analysis: re-run the solver over past rounds to
identify recurring mistakes.

---

## 14. Milestones

Build in order. Do not begin a milestone before its predecessor's acceptance
criteria pass.

| # | Milestone | Acceptance |
|---|---|---|
| M1 | `rules.toml` + loader + `GameState` | Schema validates; states hash and canonicalize correctly; property test confirms the §5 invariant |
| M2 | Action generation and transitions (§6) | Unit tests for every action including saw+beer and the inverter chance node |
| M3 | Dealer policy (§3.3) | Reproduces every documented behavior; priority order is config-driven |
| M4 | Solver + reload value (§7) | Terminates; values in [0,1]; reload fixed point converges |
| M5 | Monte Carlo harness (§12.1) | Acceptance criteria in §12.1 met |
| M6 | Agreement corpus (§12.2) | ≥90% agreement; all disagreements documented |
| M7 | TUI (§8, §9) | Full dashboard; <16 ms redraw; undo and edit both work |
| M8 | Item-value tables | Generated cheat sheet for common positions |
| M8.5 | Reload precompute performance (§7.7 items 1–2) | Full 29-key sweep completes; parallel table bit-identical to serial; memo key injective |
| — | **v1 ships** | |
| M9 | CFR engine (§7.6) | Converges heads-up; exploitability reported |
| M10 | Logging + adaptive (§13) | Profiling improves win rate against a scripted suboptimal opponent |
| M11 | 3–4 player | Target selection; approximate multi-way solver |

---

## 15. Open questions

Defaults are conservative. Every item here is a `rules.toml` edit, not a code
change.

1. **Dealer's Magnifying Glass condition** — `VERIFIED` by observation, with
   a guard our earlier draft lacked: it fires only when the Dealer does not
   already know the chambered shell **and** more than one shell remains
   (size = shells remaining in the chamber, chambered one included).
   The size guard is arguably moot on its own — at size == 1
   `knows_shell_when_one_remains` already makes "does not know" false —
   but is implemented anyway (`dealer.glass_requires_min_shells_remaining`)
   so the two conditions are not coupled by accident. *Impact: moderate —
   affects how often the Dealer reaches a known-shell state, and now also
   correctly never fires on the last shell.*
2. **Dealer item priority order** (§3.4) — no longer an open question. The
   real mechanism is `VERIFIED` by observation (a walk over the
   Dealer's item rack in *array/deal order*, not a global priority — see
   §3.4) and is **structurally inexpressible** in `GameState` without adding
   item-acquisition order as Dealer state. v1's decision, not a rule
   question: keep the fixed-list approximation, config-driven as before, and
   document it as a deliberate, accepted approximation (see
   `docs/decisions-pending.md`). *Impact: moderate — changes which lines the
   Dealer takes when holding several items; unchanged from the prior
   estimate now that the approximation is named rather than assumed away.*
3. **Reload value approximation** (§7.4) — is the fixed point accurate enough,
   or is full recursive modeling of the item draft required? To be settled
   empirically against Monte Carlo. *Impact: high in long rounds.*
4. **Burner Phone index semantics** — `VERIFIED` by observation: the
   phone's recorded targets are dropped in lockstep with the
   chamber on every eject, i.e. indices are relative and shift on ejection
   exactly as assumed. §5's sequence model handles this correctly.
   *Impact: low — only when combining phone with beer.* The **player's**
   phone is additionally non-uniform: `BurnerPhone.gd:14-16` shifts a drawn
   index of 7 (or 8) down by one (`burner_phone.player_index_decrement_from`),
   so slot 6 is twice as likely and slot 7 never appears. `VERIFIED`.
5. **Adrenaline chain depth** — the cap (default 6) is ours, not the game's.
   Verify no real position legitimately exceeds it. *Impact: low.*
6. **Multiplayer parameters** — health totals, shell counts, item dealing, and
   turn timers are all unconfirmed; sources are thin. Not blocking v1.
   *Impact: blocks v2.*
7. **Double or Nothing health reset** — `VERIFIED` by observation:
   the round-start routine resets health unconditionally at the start of every round in
   Double or Nothing, exactly as in the campaign. It never carries across
   rounds, so §1.1's objective stands as stated. *Impact: was high if wrong;
   confirmed correct.*
8. **Dealer's Burner Phone condition** — `VERIFIED` by observation,
   and the previous `ASSUMED` default (by analogy with the Magnifying Glass:
   "fires whenever an unresolved future shell exists") was **wrong**. The
   real condition has nothing to do with whether a future slot is resolved —
   precisely: `size > 2` (at least three shells remaining, chambered one
   included). Config key `dealer.burner_phone_min_shells_remaining` (default
   3), replacing the old `uses_burner_phone_when_future_shell_unknown`
   boolean. *Impact: moderate in Double or Nothing — it now correctly never
   fires with only two shells left (previously it did, whenever the one
   future slot was unresolved), and correctly fires at three-or-more shells
   even when every future slot happens to already be resolved, which
   previously suppressed it and now instead wastes the phone (see §5.1 and
   `engine/actions.py::_use_burner_phone`). Nil in the base game, where it
   holds no phone.*
9. **The Dealer's private future knowledge** — `ASSUMED` modelling choice, not
   a game rule. When the Dealer uses a Burner Phone it learns a future shell we
   never observe, and it may act on that knowledge several turns later, while we
   move in between. Representing this exactly needs a belief state; expectimax
   over `GameState` cannot express it, and branching on the phone's answer at
   use time would be strategy fusion. Default: the index is recorded in
   `dealer_knows` and supplies the Dealer's view only once it reaches the
   chamber. See `docs/dealer-knowledge.md`. *Impact: Double or Nothing only, and
   only when the Dealer holds a phone — but it biases `P(win)` upward, so M5
   must measure the bias rather than assume it is small.*

   Addendum (correctness-patch item 4): the *target distribution* itself —
   which slot the Dealer's own phone would land on — is now `VERIFIED`:
   uniform over every slot `1..n-1`, including already-resolved ones, which
   simply waste the draw. This narrows what the unobservable "guess" in
   `docs/dealer-knowledge.md`'s residual note actually ranges over, but does
   **not** resolve the observability gap (we still never see which slot was
   drawn or what it held) and does **not** change where the solver branches:
   the fix only corrected `engine/actions.py::_use_burner_phone`'s
   distribution, which both seats' phone use already routed through, and left
   `dealer.py`'s lazy-branching-at-slot0-only rule untouched. No new strategy
   fusion was introduced.
10. **What the Dealer "wants" from Adrenaline** — `ASSUMED`. §3.3 conditions the
   Dealer's Adrenaline on "the player holds an item it wants **and** it does not
   already hold that item". The second clause is precise; the first is not —
   nothing defines the want. Default: it wants item X iff X is not Adrenaline
   (§3.2: Adrenaline cannot be stolen), it does not already hold X, and X's own
   §3.3 usage condition would currently fire — i.e. it steals what it would
   immediately use. Config key
   `dealer.adrenaline_wants_item_with_satisfied_condition`. *Impact: moderate in
   Double or Nothing. A looser want (steal anything) makes the Dealer strip our
   rack faster and raises the value of spending dangerous items early, which is
   §3.3's own listed exploit; a tighter one makes Adrenaline nearly dead in its
   hands. The default sits between them and is the one consistent with every
   other Dealer condition being an IF AND ONLY IF.*
11. **Who moves first after a mid-round reload** — `VERIFIED` by observation: the round-start routine runs unconditionally on reload, and health
   is left untouched — the player moves first on every fresh load, exactly as
   defaulted. Config key `round.player_moves_first_after_reload`. *Impact:
   was moderate and one-sided if wrong; confirmed correct, so no bias.*
12. **Whether handcuffs survive a reload** — `VERIFIED` by observation, and our earlier phrasing was weaker than the truth: cuffs clear at
   the **start of every load**, not merely "at end of round" (§3.2's
   phrasing, now corrected to match) — a reload is a fresh load, so this
   subsumes the end-of-round case rather than being a separate exception to
   it. The boolean outcome our default assumed (cuffs do not survive a
   reload) is correct either way. This is also what keeps §7.4's reload table
   three-dimensional — a surviving cuff is state the key `(hp_player,
   hp_dealer, max_hp)` cannot carry, and honouring it exactly would need a
   fourth dimension. Config key `round.cuffs_clear_on_reload`. *Impact: was
   low frequency, high local magnitude if wrong; confirmed correct.*
13. **The reload table ignores carried-over items** — `ASSUMED` modelling
   choice, not a game rule, and the one place §7.4's design is knowingly
   approximate. §3.1 step 5 sends a reload back through the item phase, where
   both players are *dealt* 2–5 more items **on top of what they still hold**
   (cap 8, §3.1 step 1). `V_reload` is keyed on health alone, so it cannot see
   that rack: it values every reload as if both sides arrived empty-handed and
   were dealt a fresh draw. Carrying items exactly would put two 10-dimensional
   count vectors in the key and destroy the table. There is no config key —
   like §15.9 this is a limit of expectimax over `GameState`, not a tunable.
   *Impact: unsigned and potentially large. Hoarding items across a reload is
   a real strategy, and the solver cannot see its payoff, so it will
   systematically undervalue holding an item into an empty chamber. Whether
   the net bias on `P(win)` is up or down depends on whether we or the Dealer
   hoard better, which is exactly what M5 must measure — this is the single
   most important thing for the Monte Carlo harness to check, ahead of §15.9.*
14. **"Beer in the Dealer's hands usually helps you" is position-dependent** —
   `LIKELY`, and narrower than §3.3's "Exploitable consequences" list states.
   Found in M6, not assumed: matched positions differing only in whether the
   Dealer holds a Beer give opposite signs. With a live majority remaining
   (2L/1B, both at 3 HP) the Dealer's Beer helps us, 0.4167 -> 0.5000. At a
   *tied* count (1L/1B) it hurts us, 0.5000 -> 0.4500.

   The mechanism is specific and worth stating, because it is a property of
   the Dealer's policy rather than of Beer. At a tied count §3.3 has the
   Dealer flip a coin on its *target*, independently of the shell's true
   value — so a quarter of the time it shoots itself with a live round and
   another quarter it burns its turn on a self-inflicted blank. Both outcomes
   are ours for free. Beer's own condition ("it does not know the shell is
   live") fires unconditionally on an unresolved shell, so the Dealer ejects
   *before* reaching that coin flip, converting its own worst mistakes into a
   clean, correctly-targeted shot on the next shell. The Beer does not help
   the Dealer aim; it removes the position in which the Dealer's policy was
   about to misaim.

   Nothing here contradicts §3.3's stated behaviour — the solver is
   implementing both IF-AND-ONLY-IF conditions exactly — so this is a
   correction to the *advice*, not to the rules, and it needs no `rules.toml`
   key. The measured magnitudes were computed against §7.4's health-ratio
   stand-in table rather than a converged `V_reload`, so treat the numbers as
   illustrative and the sign as the finding. *Impact: operator-facing. §8's
   analysis board should not tell a player that the Dealer's Beer is good
   news for them without knowing the count; at parity it is the opposite.*
16. **Two Dealer item uses have outcomes we cannot observe** — `ASSUMED`, M7.
   A Dealer information action is private: we see it look, never what it saw
   (that asymmetry is the whole point of `dealer_knows`). For the Magnifying
   Glass this is harmless — the Dealer glassed the chambered round, so the
   slot is known to be 0 even though its value is not. Two cases are not
   harmless: (a) the Dealer's **Burner Phone** checks a *future* slot, and
   nothing on screen says which, so `dealer_knows` cannot be populated
   faithfully — M7 asked the operator to name the slot, which is a guess; and
   (b) the Dealer's **Inverter** on an unresolved shell (§5.2) is a chance
   node whose branch we do not observe, so our correct posterior is a
   *mixture* over both branches, which a single `GameState` cannot represent
   — M7 asks the operator for the pre-flip value, which they cannot know.
   *Impact: both run through `dealer_knows`/the chamber and so can move
   `P(win)` in either direction; (b) is the more serious because it
   fabricates knowledge rather than merely misplacing it. Neither is a
   game-rule question — the rules are clear — so neither is a `rules.toml`
   edit.*

   **(b) is superseded (2026-10-26)** by §5.2's `inverted0` bit, which
   represents this posterior exactly: `Session` no longer degrades on an
   Inverter. The history below is kept for the record.

   **(b) is now settled** as option (a) of `docs/decisions-pending.md` item
   6: the entry is refused rather than guessed. `Session` keeps the pre-flip
   chamber — the one chamber that commits to neither branch — spends the
   item, and sets `Session.degraded`; the TUI replaces the recommendation
   with a `BELIEF DEGRADED` notice until a real observation of slot 0 (a
   fired shell, a Glass, a Beer) collapses it. This applies to **either
   seat's** Inverter, not only the Dealer's: nobody learns a shell by
   inverting it, so the operator could never answer the prompt for their own
   Inverter either. A weighted belief over candidate states — option (b) of
   that entry, and the correct model — remains unbuilt; this is containment,
   not a solution.

   **(a) is now settled too**, on the operator's instruction: they cannot see
   which slot the Dealer's phone checked, so they are no longer asked. The
   prompt is removed and `Session.record_dealer_phone` takes the slot from
   `engine.dealer.dealer_phone_target` — the single rule the search already
   applies to every *future* Dealer phone use it evaluates. This does not
   make the slot known; it is still the fixed index-1 assumption whose bias
   §15.9 describes and `docs/decisions-pending.md` item 10 keeps open. What
   it fixes is *whose* assumption it is, and an inconsistency nobody had
   noticed: the operator's answer could contradict what the solver assumed
   the Dealer knew in every line searched from that same position. The TUI
   now says the slot is assumed rather than observed, and unlike (b) nothing
   is suppressed — our belief about the *shells* is untouched by a Dealer
   information action, only our model of what the Dealer knows.
15. **§9's input model does not cover every observation the TUI needs** —
   `ASSUMED`, M7. §9 lists dedicated keys for a fired shot (`l`/`b` + `s`/`d`)
   and for Glass/Phone results (`g`, `p`), but three item uses are also
   chance nodes whose real-world outcome the operator must report, and §9 is
   silent on how: Beer (resolves slot 0, structurally identical to Glass),
   Inverter on an unresolved slot (SPEC.md §5.2), and Expired Medicine
   (SPEC.md §6.1's 50/50 heal/harm). M7's default: Beer and an unresolved
   Inverter are entered the same way as Glass — select the item, then `l`/`b`
   — and Expired Medicine is entered with two new keys, `y` (healed) / `n`
   (harmed), since no existing key names a binary outcome.

   **Superseded for the Inverter.** The unresolved-Inverter prompt was
   removed when §15.16(b) was settled: the operator cannot observe that
   branch, so asking was inviting a guess. Selecting an Inverter now takes
   no follow-up key in either case — a resolved slot 0 flips exactly, an
   unresolved one degrades the belief. Beer and Expired Medicine keep the
   keys described here. These three keys
   are implemented in `buckshotcalc/tui/app.py` and are not a game-rule
   choice, only an input-model gap; a different UI convention could replace
   them without touching `buckshotcalc/engine/`. *Impact: TUI usability
   only — no effect on `P(win)` or any engine value.*
17. **Mode-gated Dealer AI, and three previously-unmodelled conditions** —
   `VERIFIED` by observation of the Dealer's behaviour, settled by
   the same read that produced items 1, 2, 4, 7, 8, 11, 12 above. Not
   previously an open question because it was previously unknown to be a
   question at all:
   - The "majority rule" shooting decision (§3.3) and the Dealer's general
     count-closure deduction (`dealer_view`'s `deduce()` beyond the trivial
     one-shell-remaining case) are both endless-mode gated:
     campaign-mode Dealers are count-blind and flip a fair coin regardless of
     the live/blank split. §3.3's table is written as if this holds
     universally; it holds only in Double or Nothing. Config: `[mode]` in
     `rules.toml` (`mode.mode = "double_or_nothing"`, the shipped default)
     read via `Rules.is_endless`. *Impact: nil for v1 (ships
     double_or_nothing, behaviour is unchanged and tested identical) — but
     material for anyone who later targets the base campaign, which is
     exactly why this is now explicit rather than silently assumed
     universal.*
   - Handcuffs, Beer, and the Magnifying Glass all carry a `size != 1` guard
     (never fire on the last shell) that v1 lacked. Config keys
     `dealer.{handcuffs,beer,glass}_requires_min_shells_remaining` (all 2).
     *Impact: a real, verified correction to the Dealer's action sequence at
     n=1 — but see the milestone report: in this engine, `P(win)` is
     provably unaffected by the handcuffs/beer guards specifically, because
     `round.cuffs_clear_on_reload` (§15.12) discards cuff state and
     `V_reload` is keyed on HP alone (§7.4), and because at n=1 the shot's
     target and damage are already forced regardless of what a
     chamber-neutral item does first. The glass guard is likewise moot on
     its own per item 1 above, kept only to decouple the two conditions.*
   - Expired Medicine gained a real, previously unmodelled conjunct:
     "holds no cigarettes" — the Dealer will not use it while holding any cigarettes.
     Config key `dealer.medicine_requires_no_cigarettes_held`. *Impact:
     unreachable under the *shipped* `dealer.item_priority` (cigarettes
     strictly precedes expired_medicine, and cigarettes' condition is a
     strict subset of medicine's, so cigarettes always preempts whenever
     both could matter) — real and measurable only under a non-default
     priority order, or if a future priority change moves medicine ahead of
     cigarettes. See `tests/test_solver.py` for a worked example
     (`P(win)` 0.5625 -> 0.5 under a medicine-first order).*

18. **Sawed state across a last-shell Beer** — `VERIFIED` game behaviour,
    `ASSUMED` approximation. Beer ejecting the last shell calls
    `StartRound(true)` directly (`ItemInteraction.gd:140-141`), skipping
    `EndTurn`, so `barrelSawedOff` carries into the next load: the first shot
    of the new load would deal 2 and the saw item is disabled
    (`PermissionManager.gd:70`). The live `Session` now carries it: it records
    that the load ended on a sawed last-shell Beer (`saw_carry`) and `new_load`
    starts the next load with `sawed=True`, so the in-load search uses the
    doubled damage. Only the reload-table value is approximated: the table is
    keyed on `(hp_player, hp_dealer, max_hp)` and `GameState.canonical` zeroes
    `sawed` on an empty chamber, so it is blind to the carried saw (widening
    the key is not justified for this line). *Impact: the reload-table value
    is slightly off on that exact line only.*

19. **Dealer's stale target after a Beer on a known blank** — `VERIFIED` by
    reading the decompile (`DealerIntelligence.gd`), Double or Nothing only.
    A known blank sets `dealerTarget = "self"` (`:100-104`, `:111`, `:157`).
    The Beer branch (`:170-175`) clears `knownShell` and `dealerKnowsShell`
    but not `dealerTarget`, and the recursive `DealerChoice` re-derives it only
    when the new shell is knowable (count closure `:96-105`, one shell `:107-112`,
    a glass `:152-158`) or the handsaw coinflip overwrites it (`:206-216`).
    Otherwise `Shoot(dealerTarget)` (`:275-276`) fires "self" at the next,
    unknown shell, even when live shells outnumber blanks. Modelled by
    `dealer._continue_stale` (key `dealer.beer_keeps_known_blank_target`): the
    rest of that Dealer turn is one atomic multi-action step. *Approximation:*
    a live session that records the Dealer's Beer and then asks for advice
    mid-turn does not know the stale target (no state bit carries it), so it
    falls back to the majority rule for that one shot. *Impact: favours the
    player (the Dealer shoots itself) in the few lines where it holds a Beer
    and a known blank.*

20. **Item draw details the reload model does not reproduce** — `VERIFIED`
    game behaviour, `ASSUMED` approximation, from the decompile audit.
    - *Per-type held caps.* `ItemManager.gd:226-232` (player) and `:349-355`
      (Dealer) draw uniformly over the item types whose per-side held count is
      still below `amount_active` (`amount_main` in the campaign, `amount_don`
      in Double or Nothing). Those caps live in scene resources
      (`AmountResource`), **not in the decompiled scripts**, so their values
      are unverified. Today the engine draws each item uniformly **with
      replacement** from the mode's item list (`solver._draw_items`) and has
      no per-type cap. *Impact: unknown until the caps are read from the
      resources; it shifts the item mix of every reload sample.*
    - *Handsaw exclusion on the first load.* `ItemManager.gd:235-237` and
      `:357-358` remove the handsaw from the pool when `currentRound == 0`
      and `startingHealth == 2`. The reload table only draws for a load after
      the first, so this never applies to it (and the operator enters the
      first load's items by hand). It would matter only if a synthetic
      first-load draw were ever added; `sim/montecarlo.py`'s random positions
      are not claimed to follow it.
    - *Heal cap.* Cigarettes and medicine cap at `roundArray[0].startingHealth`
      (`HealthCounter.gd:127,142`; the Dealer's own checks use the same value,
      `DealerIntelligence.gd:161,165`), i.e. the batch's HP, which is exactly
      `GameState.max_hp` carried through every reload. Engine matches.
    - *Carried items.* Items persist across loads of one batch, each load adds
      2-5 more, 8 slots per side, overflow lost (`ItemManager.gd:105,125-135`).
      That is §15.13's known blindness; unchanged.
21. **Campaign final-batch wire cut** — `VERIFIED` game behaviour, not
    modelled, **future milestone**. In the campaign's last batch
    (`currentBatchIndex == 2`, non-endless) a side at 2 HP or less has its
    wire cut and its HP forced to 1 (`HealthCounter.gd:91-105`). v1 targets
    Double or Nothing, where this never runs; a campaign-mode solver would
    need it in the HP transitions.
22. **Dealer steals the player's handsaw on the coinflip** — `VERIFIED` game
    behaviour, minor divergence. The handsaw coinflip
    (`DealerIntelligence.gd:206-216`) counts `hasHandsaw` over the Dealer's
    rack *including the player's items it can reach through its Adrenaline*,
    and may then pick `handsaw` and steal it. `dealer.py`
    `_condition_fires(HANDSAW)` only counts an unambiguous shoot-the-player
    intent as "wants a stolen saw", so it does not model the stolen-saw
    coinflip. *Impact: small; Double or Nothing, Dealer holds Adrenaline, the
    player holds a saw, the Dealer holds none.*
23. **Dealer knowledge after an Inverter on a shell it knew by counting** —
    **Answered 2026-10-26, `VERIFIED`:** `FigureOutShell`
    (`DealerIntelligence.gd:282-303`) counts the *true* `sequenceArray`, so the
    Dealer sees the effect of the player's Inverter in its count. The engine
    branches an `inverted0` slot 0 before the Dealer acts (§5.2), which gives
    it exactly those true counts. Original question, `ASSUMED`: The Dealer's *own* Inverter fires only on a shell it knows is
    blank, so `dealer.py` records slot 0 in `dealer_knows` after it (fixed
    2026-10-25; before, a count-only belief was lost on the flip and the
    Dealer shot itself with its own live shell). Open: when the **player**
    inverts a shell the Dealer knew only by counting (e.g. every remaining
    shell blank), does the Dealer still know it, now live? The engine says
    no (it falls back to the public counts). *Impact: small, favours the
    player; check `DealerIntelligence.gd` for whether the Dealer reads the
    player's Inverter.*

---

*MIT licensed — see LICENSE.*
