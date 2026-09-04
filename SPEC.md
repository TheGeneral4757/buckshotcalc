# BuckshotCalc — Engineering Specification

**Gamble Limited Ltd — Internal**
Confidential. Private repository. Not for distribution.

| | |
|---|---|
| Document | BuckshotCalc Engineering Specification |
| Version | 1.0 |
| Status | Approved for implementation |
| Date | 2026-09-02 |
| Owner | Gamble Limited Ltd |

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
   - Odd total → exactly one more of one type than the other.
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
| Handcuffs | Opponent skips their next turn. Cannot be applied to an already-cuffed opponent. All cuffs clear at end of round | `VERIFIED` | base |
| Beer | Ejects the chambered shell, revealing it as it ejects | `VERIFIED` | base |
| Handsaw | Doubles the damage of the chambered live round (1 → 2). **Reverts once the chambered shell is fired or ejected** | `VERIFIED` | base |
| Magnifying Glass | Reveals the chambered shell | `VERIFIED` | base |
| Adrenaline | Steal one opponent item and use it immediately. Cannot steal Adrenaline. Expires unused after a few seconds | `VERIFIED` | DoN |
| Expired Medicine | 50/50: **+2 HP** or **−1 HP** | `VERIFIED` | DoN |
| Burner Phone | Reveals one **future** shell — never the chambered one. Stacks | `VERIFIED` | DoN |
| Inverter | Flips the chambered shell: live ↔ blank | `VERIFIED` | DoN |
| Remote | Reverses turn order. Multiplayer only, **3+ players only** | `VERIFIED` | MP |

**Two corrections to earlier drafts, both now verified:**

- **The handsaw does NOT persist across turns.** It reverts once the chambered
  shell is fired *or ejected*. In practice a turn always ends in a shot, so the
  saw applies to the shot you are about to take — but **saw + beer wastes the
  saw**, which the solver must model as a real (and losing) action sequence.
- **Handcuffs clear at end of round**, and cannot be stacked on an already-cuffed
  opponent (operator-confirmed).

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
  remains**, or (Double or Nothing) it deduced the shell via Burner Phone.
- It does **not** learn anything from *your* item use. It will shoot you with a
  blank your phone revealed, and shoot itself with a live one.

**Shooting decision:**

```
if knows_chambered_shell:
    LIVE  -> shoot PLAYER
    BLANK -> shoot SELF
else:                                   # "majority rule"
    live > blank -> shoot PLAYER
    blank > live -> shoot SELF
    live == blank -> uniform 50/50 coin flip
```

**Item usage — each condition is an IF AND ONLY IF:**

| Item | Condition |
|---|---|
| Handcuffs | **Always**, whenever held and the player is not already cuffed |
| Cigarettes | Below max HP |
| Expired Medicine | Below max HP **and** HP ≥ 2 (it never risks killing itself) |
| Handsaw | It intends to shoot the player |
| Beer | It knows the shell is blank, **or** it does not know the shell is live |
| Inverter | It **knows** the chambered shell is blank (flipping it live to shoot you) |
| Adrenaline | The player holds an item it wants **and** it does not already hold that item |
| Magnifying Glass | The chambered shell is unknown — `LIKELY`, see §15.1 |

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

### 3.4 Priority ordering — `ASSUMED`

The exact order in which the Dealer evaluates its item conditions is not
documented. The default order below is a reasoned guess and **must live in
`rules.toml` as an editable list**, because it changes solver output.

```
handcuffs > cigarettes > expired_medicine > magnifying_glass
          > burner_phone > beer > adrenaline > inverter > handsaw > shoot
```

Rationale: healing and control precede information, information precedes
shell manipulation, and the handsaw resolves last because it depends on the
shooting decision that all prior steps inform.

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
| Burner Phone | Identical, on a uniformly random unresolved slot with index > 0 |
| Beer | Resolves slot 0 (it is revealed as it ejects), then pops it |
| Inverter | See §5.2 |

### 5.2 The Inverter — the subtle case

Inverting an **unresolved** shell is a chance node, not a deterministic flip:

```
with p = unknown_live / total:   slot 0 was LIVE  -> becomes BLANK, unknown_live  -= 1
otherwise:                       slot 0 was BLANK -> becomes LIVE,  unknown_blank -= 1
```

Either branch leaves slot 0 **resolved** and shrinks the pool — structurally
identical to a reveal. Inverting an already-resolved shell is a plain flip with
no pool change.

**This is why a counts-only model is insufficient.** Inverting genuinely changes
the probability of *every remaining shell*, because it consumes one shell of a
now-known type out of the pool. An implementation that tracks only
`(live, blank)` counts cannot express this and will produce wrong numbers
whenever an inverter is in play. This is the single most likely place for a
subtly incorrect implementation.

### 5.3 Full game state

```python
@dataclass(frozen=True, slots=True)
class GameState:
    chamber:      ChamberState
    hp:           tuple[int, int]        # (player, dealer)
    max_hp:       int
    items:        tuple[ItemCounts, ItemCounts]   # <= 8 total each
    sawed:        bool                   # chambered shell deals 2 damage
    cuffed:       tuple[bool, bool]      # skips next turn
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
| `USE(beer)` | Resolve slot 0 (chance node), pop it, `sawed = False`. Turn is retained |
| `USE(handsaw)` | `sawed = True`. Precondition: not already sawed |
| `USE(magnifying_glass)` | Resolve slot 0 (chance node). Turn retained |
| `USE(burner_phone)` | Resolve a uniformly random unresolved slot with index > 0. No-op if none exists |
| `USE(inverter)` | Per §5.2 |
| `USE(expired_medicine)` | Chance node: 50% `hp = min(hp+2, max_hp)`, 50% `hp -= 1`. **May reduce HP to 0 and lose the round** |
| `USE(adrenaline)` | Precondition: opponent holds ≥1 non-Adrenaline item. Branches over each stealable item: transfer it and immediately apply its `USE` |

**Turn-end rule:** a turn ends only on `SHOOT_OPPONENT`, or `SHOOT_SELF` with a
live shell. Every item use retains the turn. When a turn passes to a cuffed
player, clear their cuff and pass the turn back **without** them acting.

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

Three accelerations are deferred, **not alternatives** — they are independent
layers and compose, and the ordering below is by reward per unit of effort:

1. **Parallelize the sweep across table keys.** The keys within a sweep are
   independent by construction: Jacobi iteration already reads a frozen
   snapshot of the previous `V`, so no key's result feeds another's. Farming
   them to `multiprocessing` workers gives close to a core-count speedup *and*
   bounds memory for free, since each worker holds only its own key's memo
   (~869 K entries) instead of the union. Stdlib, and no change to the
   recursion.
2. **Pack the memo key into an integer.** The key is currently a whole frozen
   `GameState` — costly to hash and costly to retain. The state is small
   enough to bit-pack (two bits per chamber slot, both HPs, ten item counts,
   the flags), turning the memo into `dict[int, float]`. Expect a large
   constant-factor cut in both memory and hashing. Pure Python; it changes
   only how the memo is keyed, never what a state *is*, so §5.3's
   canonicalization remains the thing that defines state identity.
3. **Run the precompute under PyPy.** This profile — recursive, dict-heavy,
   pointer-chasing — is close to PyPy's best case, typically 5–15× for no code
   change. It applies only to the offline precompute, whose output is a cached
   table (§7.4); the interactive TUI path stays on CPython, so Textual is
   unaffected. Requires PyPy ≥ 3.11 for `tomllib`, per §11.

Together these should take the precompute to a few minutes per sweep with
bounded memory, which is very likely enough: this is a one-time cost whose
result lands in the fingerprint-keyed disk cache.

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

**Display requirements:**

- Alternatives always show their win %, because **the gap matters more than the
  rank**. 71% vs 70% means either is fine; 71% vs 40% means do not improvise.
- Mark strictly wasted actions with `✗` (e.g. an information item whose answer
  cannot change the decision).
- Show the chamber as discrete slots: `●` resolved live, `○` resolved blank,
  `?` unresolved — so known future shells from a phone are visible in place.
- Status flags (`SAWED OFF`, `CUFFED`) are always rendered when active.
- `[a]` swaps the recommendation panel for the analysis board: per-item
  valuations, projected line of play, per-slot probability table, and search
  diagnostics (nodes evaluated, cap reached, CFR convergence in v2). Same
  computation, more of it shown.

---

## 9. Input model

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

**Undo is unbounded and every field is directly editable.** The failure mode
that kills a tool like this is a single mis-keyed event silently poisoning every
subsequent recommendation, with no way back. Recovery must be trivial.

Every keypress applies immediately with no confirmation. Ambiguous keys are
resolved by a modal prefix (`g`, `p`), never by a prompt.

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
    cfr.py         (v2) multiplayer mixed-strategy solver
  tui/
    app.py         Textual app, keybinds, state synchronization
    panels.py      chamber, players, recommendation, analysis board
    theme.py       Gamble Limited Ltd palette and branding
  sim/
    montecarlo.py  simulation harness (§12.1)
    corpus.py      known-position agreement tests (§12.2)
    tables.py      item-value reference table generation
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
transition in §6.1 including the saw+beer waste case and the inverter chance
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
| — | **v1 ships** | |
| M9 | CFR engine (§7.6) | Converges heads-up; exploitability reported |
| M10 | Logging + adaptive (§13) | Profiling improves win rate against a scripted suboptimal opponent |
| M11 | 3–4 player | Target selection; approximate multi-way solver |

---

## 15. Open questions

Defaults are conservative. Every item here is a `rules.toml` edit, not a code
change.

1. **Dealer's Magnifying Glass condition** — `LIKELY`. Sourced from a fan
   reimplementation, not the game: "uses it whenever the chambered shell is
   unknown." Plausible but unconfirmed, and the Dealer plainly does not always
   hold one. Default: as stated. *Impact: moderate — affects how often the
   Dealer reaches a known-shell state.*
2. **Dealer item priority order** (§3.4) — `ASSUMED`. Undocumented. Default as
   listed, config-driven. *Impact: moderate — changes which lines the Dealer
   takes when holding several items.*
3. **Reload value approximation** (§7.4) — is the fixed point accurate enough,
   or is full recursive modeling of the item draft required? To be settled
   empirically against Monte Carlo. *Impact: high in long rounds.*
4. **Burner Phone index semantics** — `LIKELY`. One source states indices are
   relative and shift on ejection. §5's sequence model handles this correctly;
   confirm from play. *Impact: low — only when combining phone with beer.*
5. **Adrenaline chain depth** — the cap (default 6) is ours, not the game's.
   Verify no real position legitimately exceeds it. *Impact: low.*
6. **Multiplayer parameters** — health totals, shell counts, item dealing, and
   turn timers are all unconfirmed; sources are thin. Not blocking v1.
   *Impact: blocks v2.*
7. **Double or Nothing health reset** — confirm health resets each round in DoN
   exactly as in the campaign. If it ever carried across rounds, the objective
   in §1.1 would need revisiting. *Impact: high if wrong, low probability.*
8. **Dealer's Burner Phone condition** — `ASSUMED`. §3.3's item table states an
   IF-AND-ONLY-IF for eight items, but `burner_phone` appears in §3.4's priority
   order with no condition of its own. Default by analogy with the Magnifying
   Glass: the Dealer uses it whenever it holds one and an unresolved future
   shell exists. Config key `dealer.uses_burner_phone_when_future_shell_unknown`.
   *Impact: moderate in Double or Nothing — it governs how often the Dealer
   reaches a known-shell state on a later slot, and therefore how much of its
   §3.3 "majority rule" guessing it replaces with knowledge. Nil in the base
   game, where it holds no phone.*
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
11. **Who moves first after a mid-round reload** — `ASSUMED`. §3.1 step 4 says
   "the player always moves first", and step 5 routes a reload back through the
   item and loading phases into the main phase — which reads as the player
   moving first on every fresh load, not only on a fresh round. Nothing states
   it directly. Config key `round.player_moves_first_after_reload`. *Impact:
   moderate and one-sided. The first mover on a fresh chamber holds a real
   edge (a free blank self-shot chain is available to them first), so if this
   is wrong every reload value is biased upward by roughly the size of that
   edge, and reload values feed every non-terminal line in a long round.*
12. **Whether handcuffs survive a reload** — `ASSUMED`. §3.2 says cuffs clear at
   *end of round*; a reload is not the end of a round, so a cuff applied on the
   last shell of a load could plausibly still deny the first turn of the next
   one. Default: they clear. This is also what keeps §7.4's reload table
   three-dimensional — a surviving cuff is state the key `(hp_player,
   hp_dealer, max_hp)` cannot carry, and honouring it exactly would need a
   fourth dimension. Config key `round.cuffs_clear_on_reload`. *Impact: low
   frequency, high local magnitude. It only fires when the chamber empties on
   the shot immediately after a cuff, but in those positions it swings a full
   turn.*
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
   faithfully — M7 asks the operator to name the slot, which is a guess; and
   (b) the Dealer's **Inverter** on an unresolved shell (§5.2) is a chance
   node whose branch we do not observe, so our correct posterior is a
   *mixture* over both branches, which a single `GameState` cannot represent
   — M7 asks the operator for the pre-flip value, which they cannot know.
   Both currently over-commit our belief to one branch. *Impact: both run
   through `dealer_knows`/the chamber and so can move `P(win)` in either
   direction; (b) is the more serious because it fabricates knowledge rather
   than merely misplacing it. Neither is a game-rule question — the rules are
   clear — so neither is a `rules.toml` edit; resolving (b) properly needs a
   belief-state representation decision, recorded in
   `docs/decisions-pending.md`.*
15. **§9's input model does not cover every observation the TUI needs** —
   `ASSUMED`, M7. §9 lists dedicated keys for a fired shot (`l`/`b` + `s`/`d`)
   and for Glass/Phone results (`g`, `p`), but three item uses are also
   chance nodes whose real-world outcome the operator must report, and §9 is
   silent on how: Beer (resolves slot 0, structurally identical to Glass),
   Inverter on an unresolved slot (SPEC.md §5.2), and Expired Medicine
   (SPEC.md §6.1's 50/50 heal/harm). M7's default: Beer and an unresolved
   Inverter are entered the same way as Glass — select the item, then `l`/`b`
   — and Expired Medicine is entered with two new keys, `y` (healed) / `n`
   (harmed), since no existing key names a binary outcome. These three keys
   are implemented in `buckshotcalc/tui/app.py` and are not a game-rule
   choice, only an input-model gap; a different UI convention could replace
   them without touching `buckshotcalc/engine/`. *Impact: TUI usability
   only — no effect on `P(win)` or any engine value.*

---

*Gamble Limited Ltd — Internal. Confidential.*
