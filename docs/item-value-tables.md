# BuckshotCalc — item-value reference table (SPEC.md §14, M8)

- rules fingerprint: 7b1d343cd0b57ae00621e99ecdaef44f777445341b6e7cd6b3eb3cdeb9654de5
- mode: BASE
- reload model: health-ratio stand-in: P = hp_player / (hp_player + hp_dealer) (NOT the shipped V_reload fixed point; see docs/decisions-pending.md items 1-3 and SPEC.md §7.7)
- position family: fresh unresolved loads, both players at full HP, shell totals [2, 3, 4] (the 3 smallest legal), player holds exactly one item from rules.items.base_items, dealer holds nothing.
- excludes: resolved chamber slots, non-full/unequal HP, multi-item holdings, Adrenaline steals, Double or Nothing / multiplayer items.
- columns: 'value' and 'delta' are for HOLDING the item and playing best from there — what the item is worth. 'use now?' is the narrower question of whether spending it immediately is the best move: 'hold' means it is worth having but not yet worth using.
- GENERATED FILE — see buckshotcalc/sim/tables.py for how, and docs/decisions-pending.md for why this family and not another.

## HP 2/2  1L1B

Baseline (no items): **0.5000** (best action: SHOOT SELF)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5000 | +0.0000 | yes |
| handcuffs | 0.6667 | +0.1667 | yes |
| beer | 0.5833 | +0.0833 | yes |
| handsaw | 0.6667 | +0.1667 | yes |
| magnifying_glass | 0.6667 | +0.1667 | yes |

## HP 2/2  2L1B

Baseline (no items): **0.6667** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.7500 | +0.0833 | hold |
| handcuffs | 0.6667 | +0.0000 | yes |
| beer | 0.6667 | +0.0000 | hold |
| handsaw | 0.8333 | +0.1667 | yes |
| magnifying_glass | 0.6667 | +0.0000 | yes |

## HP 2/2  1L2B

Baseline (no items): **0.5556** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5833 | +0.0278 | hold |
| handcuffs | 0.5556 | +0.0000 | yes |
| beer | 0.5556 | +0.0000 | hold |
| handsaw | 0.6667 | +0.1111 | yes |
| magnifying_glass | 0.5556 | +0.0000 | yes |

## HP 2/2  2L2B

Baseline (no items): **0.5833** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.6806 | +0.0972 | hold |
| handcuffs | 0.7500 | +0.1667 | yes |
| beer | 0.6667 | +0.0833 | hold |
| handsaw | 0.7500 | +0.1667 | hold |
| magnifying_glass | 0.7500 | +0.1667 | yes |

## HP 3/3  1L1B

Baseline (no items): **0.5000** (best action: SHOOT SELF)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5000 | +0.0000 | yes |
| handcuffs | 0.6000 | +0.1000 | yes |
| beer | 0.5500 | +0.0500 | yes |
| handsaw | 0.5750 | +0.0750 | yes |
| magnifying_glass | 0.6000 | +0.1000 | yes |

## HP 3/3  2L1B

Baseline (no items): **0.5833** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.6333 | +0.0500 | hold |
| handcuffs | 0.5833 | +0.0000 | yes |
| beer | 0.5833 | +0.0000 | hold |
| handsaw | 0.7222 | +0.1389 | yes |
| magnifying_glass | 0.5833 | +0.0000 | yes |

## HP 3/3  1L2B

Baseline (no items): **0.5333** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5500 | +0.0167 | hold |
| handcuffs | 0.5333 | +0.0000 | yes |
| beer | 0.5333 | +0.0000 | hold |
| handsaw | 0.5833 | +0.0500 | yes |
| magnifying_glass | 0.5333 | +0.0000 | yes |

## HP 3/3  2L2B

Baseline (no items): **0.5417** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5917 | +0.0500 | hold |
| handcuffs | 0.6250 | +0.0833 | yes |
| beer | 0.5833 | +0.0417 | hold |
| handsaw | 0.6528 | +0.1111 | yes |
| magnifying_glass | 0.6250 | +0.0833 | yes |

## HP 4/4  1L1B

Baseline (no items): **0.5000** (best action: SHOOT SELF)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5000 | +0.0000 | yes |
| handcuffs | 0.5714 | +0.0714 | yes |
| beer | 0.5357 | +0.0357 | yes |
| handsaw | 0.5476 | +0.0476 | yes |
| magnifying_glass | 0.5714 | +0.0714 | yes |

## HP 4/4  2L1B

Baseline (no items): **0.5556** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5913 | +0.0357 | hold |
| handcuffs | 0.5556 | +0.0000 | yes |
| beer | 0.5556 | +0.0000 | hold |
| handsaw | 0.6333 | +0.0778 | yes |
| magnifying_glass | 0.5556 | +0.0000 | yes |

## HP 4/4  1L2B

Baseline (no items): **0.5238** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5357 | +0.0119 | hold |
| handcuffs | 0.5238 | +0.0000 | yes |
| beer | 0.5238 | +0.0000 | hold |
| handsaw | 0.5556 | +0.0317 | yes |
| magnifying_glass | 0.5238 | +0.0000 | yes |

## HP 4/4  2L2B

Baseline (no items): **0.5278** (best action: SHOOT DEALER)

| item | value (holding) | delta vs. baseline | use now? |
|---|---:|---:|:---:|
| cigarettes | 0.5615 | +0.0337 | hold |
| handcuffs | 0.5833 | +0.0556 | yes |
| beer | 0.5556 | +0.0278 | hold |
| handsaw | 0.5889 | +0.0611 | yes |
| magnifying_glass | 0.5833 | +0.0556 | yes |

