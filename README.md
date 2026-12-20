# ExactSplit

**Code Olympics Winter Championship 2026 — Precision track.**

Split money exactly, to the minor unit, with a full audit trail.
Python 3.9+, standard library only, no dependencies, no network.

## Run it

```bash
python3 -m exactsplit bill examples/dinner.json   # itemized bill -> audit
python3 -m exactsplit split < examples/split.json # one total, weighted
python3 -m exactsplit money 1,234.5               # validate an amount
```

## Test it (one command)

```bash
python3 -m unittest discover -s tests -v
```

58 tests: hand-computed cases, seeded property tests (2,000 random
splits checked for conservation, fairness and determinism), a
malformed/ambiguous-input corpus, and CLI tests through a real
subprocess, including hostile inputs (empty, invalid UTF-8, duplicate
JSON keys, floats, 2 MiB input, 5,000-digit integers, 5,000-deep
nesting, UTF-8 BOM, trailing garbage). Every hostile input exits 2 with one JSON error object on
stderr — never a traceback.

## The problem

Splitting a bill sounds trivial until the cents stop adding up.
The naive implementation — divide, round each share — breaks the one
thing users actually check: splitting 10.00 three ways gives
3.33 + 3.33 + 3.33 = 9.99. Floats make it worse (0.1 has no exact
binary representation, so `round()` results depend on representation
error). Real group-expense, invoicing and cost-allocation code hits
the same wall at larger scale: itemized bills where some people share
some items, tax and tip that must be allocated in proportion, refunds,
discounts, zero-decimal currencies. When the total is off by a cent,
somebody's ledger does not reconcile and trust in the tool dies.

ExactSplit's answer is a small, fully specified allocation core:

- **Conservation.** Shares always sum to the total, at every stage
  (each item, tax, tip, discount, grand total). This is asserted in
  code and property-tested.
- **Fairness bound.** Every share is within one minor unit of its
  exact rational quota (`total * weight / sum(weights)`).
- **Determinism.** Largest-remainder allocation; ties break by
  participant order. Same input, same output, on any machine — which
  is what makes the audit trail meaningful.
- **No floats, anywhere.** Money is integer minor units; weights are
  exact rationals (`"1.5"`, `"3/2"`, `"33.333%"`). JSON numbers with
  fractional parts are rejected at the parser, because by the time a
  float exists the exact value is already gone.
- **Ambiguity is refused, not guessed.** See the edge-case list below.
  A wrong guess moves money; a clear error moves nothing.

## Input format

Itemized bill (`bill` command):

```json
{
  "currency_exponent": 2,
  "participants": ["Alice", "Bob", "Carol"],
  "items": [
    {"name": "Pizza", "price": "20.00",
     "shared_by": ["Alice", "Bob", "Carol"]},
    {"name": "Wine", "price": "15.00",
     "shared_by": {"Alice": "2", "Bob": "1"}},
    {"name": "Salad", "price_cents": 999, "shared_by": ["Carol"]}
  ],
  "tax":      {"rate_bps": 875},
  "tip":      {"rate_bps": 1500},
  "discount": {"amount": "5.00"}
}
```

- `currency_exponent`: fractional digits of the currency (2 = USD/EUR,
  0 = JPY, 3 = KWD). Default 2, range 0–6.
- Each item has exactly one of `price` (string) / `price_cents`
  (integer minor units), and `shared_by` as a name list (equal) or a
  name→weight object.
- `tax` / `tip` / `discount` each take exactly one of `rate_bps`
  (basis points of the pre-discount subtotal, rounded
  half-away-from-zero), `amount` (string) or `amount_cents`.
  Each is allocated in proportion to participants' item subtotals as
  its own conserved split. A zero subtotal pays zero tax/tip and
  receives zero discount.
- Output is an audit: per-item shares, per-participant
  subtotal/tax/tip/discount/total, and grand totals. Every number in
  it sums exactly.

Simple split (`split` command):
`{"total": "10.00", "shares": {"Alice": "1", "Bob": "2"}}`.

## Design decisions

- **Largest remainder, not sequential rounding.** Rounding each share
  independently breaks conservation; giving the whole remainder to one
  person breaks fairness. Largest remainder keeps both, with a proof
  simple enough to state in one paragraph (see `exactsplit/core.py`).
- **Sign symmetry.** A refund mirrors a charge cent-for-cent:
  `split(-100, [1,1,1]) == [-34,-33,-33]`, the exact negation of the
  positive split. Floor-based splitting alone would give
  `[-33,-33,-34]` and a refund would not reverse the original charge.
- **Rounding mode is specified.** Rate-derived tax/tip totals round
  half-away-from-zero. Python's built-in `round()` is banker's
  rounding (`round(2.5) == 2`), which is a fine convention but must
  never be inherited by accident in money code.
- **Strict money grammar.** Canonical forms only: optional `-`,
  digits with optional correctly-grouped thousands commas, optional
  fraction of at most `exponent` digits. Everything else is an error
  with a reason, because each rejected form is ambiguous somewhere in
  the world (`12,34` is twelve-point-three-four in much of Europe).
- **Unknown fields are errors.** A typo'd `currancy` field silently
  ignored while money moves is a bug factory; strictness here is the
  feature.
- **Bounded everything.** Input ≤ 1 MiB, ≤ 10,000 participants/items,
  amounts ≤ 1,000 digits, names ≤ 200 chars. Bounds are far beyond
  real use and turn resource-exhaustion inputs into clean errors.
- **Errors are data.** Every input failure is
  `{"error": {"code": ..., "message": ..., "path": ...}}` on stderr
  with exit code 2. Codes are stable and machine-readable
  (`ZERO_WEIGHTS`, `AMBIGUOUS_ALLOCATION`, `DUPLICATE_KEY`, …).

## Edge cases covered (named, and tested)

Empty input / empty participants / empty `shared_by`; all-zero weights
with a non-zero total (refused — nobody to allocate to) and with a zero
total (all zeros); zero-weight participants (always 0); a single
participant; total smaller than the participant count; negative
totals and refund items; mixed-sign subtotals under tax allocation;
discount larger than the subtotal (grand total goes negative, still
conserved); tax/tip/discount non-zero while subtotals cancel to zero
(refused as genuinely ambiguous); zero-decimal and three-decimal
currencies; huge amounts (10^60 splits exactly; >1,000 digits
refused); duplicate participants, duplicate `shared_by` entries,
duplicate JSON keys; unknown participants and unknown fields;
booleans where integers belong (`true` is not `1` here); floats,
`NaN`, `Infinity` in JSON; invalid UTF-8; control characters and lone
surrogates in names; Unicode names (including emoji); malformed money
(`+1.00`, `.5`, `1.`, `001.00`, `-0.00`, `1e3`, `$1.00`, `12,34.00`,
`1.234` at exponent 2, non-ASCII digits); malformed weights (`-1`,
`1/0`, `1,5`, `50%%`); 1,000-participant bills; deeply nested JSON.

## Explicitly not handled

- **Currency conversion / multi-currency bills.** One exponent per
  bill; converting needs an exchange-rate source and its own rounding
  policy, which would compromise the exactness guarantee.
- **Jurisdiction tax rules.** Tax is a rate or an amount on the
  pre-discount subtotal. Tax-after-discount, per-item tax classes and
  tax-inclusive pricing are real variations we do not model.
- **Caps, floors and "Alice pays at most X".** Constrained allocation
  is a different (iterative) algorithm; bolting it on would weaken
  the fairness bound's statement.
- **Settlement ("who pays whom").** The audit says what each person
  owes, not the minimal set of transfers to settle up.
- **Persistence, accounts, UI.** This is a library + CLI core.
- Amounts beyond the stated bounds are refused, not approximated.

## AI tool usage

Built with an AI coding assistant (Muse) during the competition
window, at the entrant's direction: problem selection, specification,
implementation and tests were produced in dialogue with the assistant,
and every claim in this README is backed by the test suite above,
which the judges can run. No code was copied from existing projects;
the allocation method is the classical largest-remainder method.

## Layout

```
exactsplit/core.py    allocation core, exact weights, rounding
exactsplit/money.py   strict money grammar, formatting
exactsplit/bill.py    bill validation + staged allocation + audit
exactsplit/cli.py     strict JSON loading, commands, error contract
tests/                unit, property, corpus and subprocess CLI tests
examples/             dinner.json (itemized), split.json (simple)
```

MIT licensed.
