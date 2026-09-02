# Architecture note — the Dealer's private knowledge

*Resolves an ambiguity in SPEC.md §7.3. Binding on M3 (dealer policy) and M4
(solver). Written before either was implemented.*

## The problem

`GameState.dealer_knows` holds slot indices **the Dealer resolved itself**. Such
a slot may be unresolved for us: we watch the Dealer use a Magnifying Glass, but
we do not see the answer. The Dealer's subsequent behaviour then depends on a
value we do not have.

SPEC.md §7.3 says to "branch as a chance node weighted by our belief". That is
correct but underspecified in one important way: **when** to branch, and what
the successor state may be allowed to know.

The naive reading — resolve the slot for both sides the moment the Dealer
resolves it, then branch — is wrong, and wrong in the direction that flatters
the tool. It is textbook **strategy fusion**: the search would let *our* play
diverge between branches we cannot actually distinguish, and report the average
of two informed lines as if it were achievable. The number comes back too high,
and no test of the form "values are in [0,1]" catches it.

## The rule

**Branch lazily, at the moment the Dealer's policy consults the value — never at
the moment the Dealer acquires it.**

Concretely:

1. A Dealer information action (Glass, Burner Phone) adds an index to
   `dealer_knows` and **does not resolve the slot for us**. No chance node. The
   chamber's pool is untouched, because our belief is untouched.
2. At a Dealer decision node, if the policy needs slot 0's value and
   `0 in dealer_knows` while `slots[0] is None` for us, *then* open a chance
   node weighted by `p_live()` — and inside each branch the slot is resolved for
   us as well.

Step 2's last clause needs justification, and it has one.

## Why resolving inside the branch is sound here

Resolving slot 0 for ourselves inside the branch is only legitimate if the
Dealer's action tells us the value anyway. In v1 it always does. Every Dealer
behaviour whose *condition* depends on the hidden value produces an observation
that discloses it:

| Dealer behaviour (SPEC.md §3.3) | Depends on value? | What we observe |
|---|---|---|
| Shoot player / shoot self, knowing the shell | yes | the target — and the shot resolves the shell regardless |
| Beer (knows blank, or does not know live) | yes | whether beer was used; and the ejection reveals the shell |
| Inverter (only when it knows blank) | yes | whether the inverter was used |
| Handsaw (only when intending to shoot us) | yes | the saw, and then the shot |
| Magnifying Glass (shell unknown) | no | — |
| Burner Phone | no | — |
| Handcuffs / Cigarettes / Medicine | no | — |

The two behaviours that do *not* depend on the value are exactly the two that
acquire it. So the Dealer never carries a secret across a node where we must
act: by the time the secret changes its behaviour, the behaviour has told us the
secret.

**Therefore v1 is exact under lazy branching**, with no strategy-fusion error.
That is a property of the Dealer's deterministic policy, not a general one — it
does not survive into v2, where a human opponent may hold information and act on
it in ways that do not disclose it. v2's CFR engine exists precisely because
this argument stops working.

## Consequences for implementers

- `dealer_knows` is **never** used to resolve a slot in `ChamberState`. If a
  diff makes an information item write to both, that is the bug this note
  exists to prevent.
- Never consult our resolved slots when evaluating a Dealer condition. The
  Dealer's view is `dealer_knows`, full stop. Leaking our knowledge into its
  decisions makes it look far stronger than it is and drags every
  recommendation toward excessive caution (SPEC.md §7.3).
- Indices in `dealer_knows` renumber when a shell pops, and index 0 drops. That
  is the same relative-index mechanism the Burner Phone relies on
  (SPEC.md §3.2, `LIKELY`).
- The Dealer's coin flip on equal live/blank is a plain chance node with no
  hidden state, unrelated to any of the above.
- Add an M6 corpus entry for it: a position where the Dealer has glassed and we
  have not, whose value must equal the belief-weighted mixture of the two
  observable continuations — computed by hand, not by the solver.
