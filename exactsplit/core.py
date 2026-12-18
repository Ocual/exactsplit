"""Exact allocation core.

The one invariant everything else serves:

    sum(shares) == total            (conservation, to the minor unit)
    |share_i - quota_i| < 1         (nobody is a full cent from fair)
    weight_i == 0  =>  share_i == 0 (when weights are non-negative)

where quota_i = total * weight_i / sum(weights) as an exact rational.
All arithmetic is integer / fractions.Fraction. No float ever touches
money here: 0.1 has no exact binary representation, and rounding each
share independently (the naive approach) breaks conservation -- splitting
10.00 three ways naively gives 3.33+3.33+3.33 = 9.99.

Method: largest remainder. Floor every quota, then hand the leftover
minor units one each to the largest fractional remainders. Ties break
by participant order (earlier wins), so results are deterministic and
reproducible across runs and machines -- the same input always produces
the same output, which is what makes an audit trail possible.

Sign rules (specified, not emergent):
  * Negative total, non-negative weights: split the absolute value and
    negate, so split(-100, [1,1,1]) == [-34,-33,-33], the exact mirror
    of split(100, [1,1,1]). A refund reverses a charge cent for cent.
  * All weights non-positive: symmetric mirror of the above.
  * Mixed-sign weights (only reachable internally, e.g. allocating tax
    over subtotals where one person has a refund item): floor toward
    negative infinity, leftover units to largest fractional parts.
    Conservation and the within-one-cent bound still hold.
"""

import re
from fractions import Fraction

from .errors import ExactSplitError

MAX_PARTICIPANTS = 10000
MAX_WEIGHT_DIGITS = 100

_DECIMAL_RE = re.compile(r"^(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)$")
_FRACTION_RE = re.compile(r"^([0-9]+)/([0-9]+)$")


def parse_weight(value, path=None):
    """Parse an exact non-negative weight.

    Accepted: a JSON integer >= 0, or a string in one of these forms:
    "3", "1.5", ".5", "3/2" (exact ratio), "33.333%" (percent, /100).
    Rejected: floats (binary, inexact), negative values, exponent
    notation, empty strings, "1/0", anything with spaces or signs.
    """
    if isinstance(value, bool):
        raise ExactSplitError(
            "INVALID_TYPE", "weight must not be a boolean", path)
    if isinstance(value, int):
        if value < 0:
            raise ExactSplitError(
                "NEGATIVE_WEIGHT", "weight must be non-negative", path)
        if len(str(value)) > MAX_WEIGHT_DIGITS:
            raise ExactSplitError(
                "OUT_OF_RANGE",
                "weight exceeds %d digits" % MAX_WEIGHT_DIGITS, path)
        return Fraction(value)
    if not isinstance(value, str):
        raise ExactSplitError(
            "INVALID_TYPE",
            "weight must be an integer or an exact string like \"1.5\", "
            "\"3/2\" or \"33.333%%\", not %s; floats are rejected because "
            "they are inexact" % type(value).__name__, path)
    text = value
    if text == "":
        raise ExactSplitError("EMPTY_INPUT", "weight is empty", path)
    if len(text) > MAX_WEIGHT_DIGITS + 2:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "weight exceeds %d digits" % MAX_WEIGHT_DIGITS, path)
    percent = text.endswith("%")
    if percent:
        text = text[:-1]
    frac_match = _FRACTION_RE.match(text)
    if frac_match:
        if percent:
            raise ExactSplitError(
                "INVALID_WEIGHT",
                "a ratio weight cannot also carry a %% sign", path)
        numerator, denominator = (int(g) for g in frac_match.groups())
        if denominator == 0:
            raise ExactSplitError(
                "INVALID_WEIGHT", "weight ratio has denominator 0", path)
        return Fraction(numerator, denominator)
    if not _DECIMAL_RE.match(text):
        raise ExactSplitError(
            "INVALID_WEIGHT",
            "%r is not an exact weight (expected \"3\", \"1.5\", \"3/2\" "
            "or \"33.333%%\"; no sign, spaces, or exponent notation)"
            % (value[:40],), path)
    weight = Fraction(text)  # Fraction parses decimal strings exactly
    if percent:
        weight /= 100
    return weight


def split_cents(total, weights):
    """Split integer `total` minor units by exact rational `weights`.

    Returns a list of ints, same length as weights, summing to total.
    Raises ExactSplitError if there are no weights, or all weights are
    zero while total is non-zero (there is nobody to give the money to;
    inventing a recipient would be a silent lie). All-zero weights with
    a zero total legitimately return all zeros.
    """
    if isinstance(total, bool) or not isinstance(total, int):
        raise ExactSplitError("INVALID_TYPE", "total must be an integer")
    weights = list(weights)
    if not weights:
        raise ExactSplitError(
            "EMPTY_INPUT", "cannot split among zero participants")
    if len(weights) > MAX_PARTICIPANTS:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "at most %d participants" % MAX_PARTICIPANTS)
    for w in weights:
        if not isinstance(w, Fraction):
            raise ExactSplitError(
                "INVALID_TYPE", "weights must be Fraction instances")
    weight_sum = sum(weights, Fraction(0))
    if weight_sum == 0:
        if total == 0:
            return [0] * len(weights)
        raise ExactSplitError(
            "ZERO_WEIGHTS",
            "all weights are zero but the total is non-zero; "
            "there is nobody to allocate to")
    if all(w <= 0 for w in weights):
        # Mirror: quotas are unchanged if total and weights both flip
        # sign, so compute the flipped split and negate it back.
        return [-s for s in split_cents(-total, [-w for w in weights])]
    if total < 0 and all(w >= 0 for w in weights):
        return [-s for s in split_cents(-total, weights)]

    quotas = [Fraction(total) * w / weight_sum for w in weights]
    floors = [q.numerator // q.denominator for q in quotas]  # floor
    leftover = total - sum(floors)
    # leftover == sum of fractional parts, an integer in [0, n).
    order = sorted(
        range(len(weights)),
        key=lambda i: (-(quotas[i] - floors[i]), i))
    shares = list(floors)
    for i in order[:leftover]:
        shares[i] += 1
    assert sum(shares) == total  # conservation; cannot fail by construction
    return shares


def round_half_away(value):
    """Round an exact Fraction to the nearest integer, halves away from
    zero (so round(-2.5) == -3, mirroring round(2.5) == 3). Used for
    tax/tip totals derived from a rate; the rounding mode is part of
    the spec, not a platform default (Python's round() is banker's
    rounding and would give round(2.5) == 2)."""
    if not isinstance(value, Fraction):
        raise ExactSplitError("INVALID_TYPE", "value must be a Fraction")
    floor = value.numerator // value.denominator
    frac = value - floor
    if frac > Fraction(1, 2):
        return floor + 1
    if frac < Fraction(1, 2):
        return floor
    # Exactly half: away from zero.
    return floor + 1 if value >= 0 else floor
