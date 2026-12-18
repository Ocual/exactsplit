"""Itemized bill allocation with a full audit trail.

Input document (JSON-shaped dict; see README for the full spec):

    {
      "currency_exponent": 2,                  # optional, default 2
      "participants": ["Alice", "Bob"],
      "items": [
        {"name": "Pizza", "price": "20.00",
         "shared_by": ["Alice", "Bob"]},       # equal split, or
        {"name": "Wine", "price_cents": 1500,
         "shared_by": {"Alice": "2", "Bob": "1"}}  # weighted
      ],
      "tax":      {"rate_bps": 875},           # or {"amount": "3.06"}
      "tip":      {"rate_bps": 1500},          # or {"amount": "5.25"}
      "discount": {"amount": "5.00"}
    }

Rules that are specified rather than left to chance:
  * Unknown fields anywhere are rejected (a typo'd field must not be
    silently ignored while money moves).
  * Each item carries exactly one of price / price_cents.
  * tax, tip and discount are each allocated in proportion to
    participants' item subtotals, each as its own conserved split, so
    every stage of the audit sums exactly. A participant with a zero
    subtotal pays zero tax/tip and receives zero discount.
  * rate_bps totals are computed on the pre-discount subtotal and
    rounded half-away-from-zero to the minor unit (see core).
  * If tax/tip/discount is non-zero but every subtotal is zero (or
    subtotals cancel to zero), allocation is genuinely ambiguous and
    is rejected rather than guessed.
  * Item prices may be negative (a refund/void line). Discount and tip
    amounts must be non-negative; a tax amount may be negative (credit).
  * A discount may exceed the subtotal; the grand total then goes
    negative and is still conserved exactly. (Whether a shop should
    allow that is a business rule, not an arithmetic one.)
"""

from fractions import Fraction

from .core import MAX_PARTICIPANTS, parse_weight, round_half_away, split_cents
from .errors import ExactSplitError
from .money import check_exponent, format_money, parse_money

MAX_ITEMS = 10000
MAX_NAME_LENGTH = 200
MAX_RATE_BPS = 100000  # 1000%; beyond that is a typo, not a tax rate

_TOP_KEYS = {"currency_exponent", "participants", "items",
             "tax", "tip", "discount"}
_ITEM_KEYS = {"name", "price", "price_cents", "shared_by"}
_CHARGE_KEYS = {"rate_bps", "amount", "amount_cents"}


def _reject_unknown(obj, allowed, path):
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise ExactSplitError(
            "UNKNOWN_FIELD",
            "unknown field(s) %s; allowed: %s"
            % (", ".join(unknown), ", ".join(sorted(allowed))), path)


def _check_name(name, path, what="name"):
    if not isinstance(name, str):
        raise ExactSplitError(
            "INVALID_TYPE", "%s must be a string" % what, path)
    if name.strip() == "":
        raise ExactSplitError(
            "EMPTY_INPUT", "%s must not be empty or all whitespace" % what,
            path)
    if len(name) > MAX_NAME_LENGTH:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "%s exceeds %d characters" % (what, MAX_NAME_LENGTH), path)
    for ch in name:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or 0xD800 <= code <= 0xDFFF:
            raise ExactSplitError(
                "INVALID_NAME",
                "%s contains control or lone-surrogate characters" % what,
                path)
    return name


def _amount_cents(obj, exponent, path, price_keys=("price", "price_cents")):
    """Exactly one of the string / integer amount forms must be present."""
    present = [k for k in price_keys if k in obj]
    if len(present) != 1:
        raise ExactSplitError(
            "INVALID_AMOUNT",
            "exactly one of %s must be present" % " / ".join(price_keys),
            path)
    key = present[0]
    if key.endswith("_cents"):
        value = obj[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ExactSplitError(
                "INVALID_TYPE", "%s must be an integer" % key,
                ("%s.%s" % (path, key)) if path else key)
        if len(str(abs(value))) > 1000:
            raise ExactSplitError(
                "OUT_OF_RANGE", "%s exceeds 1000 digits" % key,
                ("%s.%s" % (path, key)) if path else key)
        return value
    return parse_money(obj[key], exponent,
                       ("%s.%s" % (path, key)) if path else key)


def _charge_total(charge, subtotal, exponent, path, allow_negative_amount):
    """Resolve a tax/tip/discount block to a total in minor units."""
    if charge is None:
        return 0
    if not isinstance(charge, dict):
        raise ExactSplitError(
            "INVALID_TYPE", "%s must be an object" % path, path)
    _reject_unknown(charge, _CHARGE_KEYS, path)
    forms = [k for k in ("rate_bps", "amount", "amount_cents") if k in charge]
    if len(forms) != 1:
        raise ExactSplitError(
            "INVALID_AMOUNT",
            "%s must carry exactly one of rate_bps / amount / amount_cents"
            % path, path)
    if forms[0] == "rate_bps":
        rate = charge["rate_bps"]
        if isinstance(rate, bool) or not isinstance(rate, int):
            raise ExactSplitError(
                "INVALID_TYPE", "rate_bps must be an integer",
                path + ".rate_bps")
        if not 0 <= rate <= MAX_RATE_BPS:
            raise ExactSplitError(
                "OUT_OF_RANGE",
                "rate_bps must be between 0 and %d" % MAX_RATE_BPS,
                path + ".rate_bps")
        return round_half_away(Fraction(subtotal * rate, 10000))
    total = _amount_cents(charge, exponent, path,
                           price_keys=("amount", "amount_cents"))
    if total < 0 and not allow_negative_amount:
        raise ExactSplitError(
            "NEGATIVE_AMOUNT", "%s amount must be non-negative" % path, path)
    return total


def _allocate_charge(total, subtotals, path):
    """Allocate a charge total in proportion to subtotals (signed)."""
    if total == 0:
        return [0] * len(subtotals)
    if sum(subtotals) == 0:
        raise ExactSplitError(
            "AMBIGUOUS_ALLOCATION",
            "%s is non-zero but participant subtotals sum to zero, so "
            "there is no proportional basis to allocate it on" % path, path)
    return split_cents(total, [Fraction(s) for s in subtotals])


def split_bill(document):
    """Validate and allocate a bill document. Returns the audit dict."""
    if not isinstance(document, dict):
        raise ExactSplitError(
            "INVALID_TYPE", "bill document must be a JSON object")
    _reject_unknown(document, _TOP_KEYS, None)
    exponent = check_exponent(
        document.get("currency_exponent", 2), "currency_exponent")

    participants = document.get("participants")
    if not isinstance(participants, list) or not participants:
        raise ExactSplitError(
            "EMPTY_INPUT", "participants must be a non-empty list",
            "participants")
    if len(participants) > MAX_PARTICIPANTS:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "at most %d participants" % MAX_PARTICIPANTS, "participants")
    names = []
    seen = set()
    for i, raw in enumerate(participants):
        name = _check_name(raw, "participants[%d]" % i, "participant name")
        if name in seen:
            raise ExactSplitError(
                "DUPLICATE_PARTICIPANT",
                "participant %r appears more than once" % name,
                "participants[%d]" % i)
        seen.add(name)
        names.append(name)
    index = {name: i for i, name in enumerate(names)}

    items = document.get("items")
    if not isinstance(items, list):
        raise ExactSplitError(
            "INVALID_TYPE", "items must be a list", "items")
    if len(items) > MAX_ITEMS:
        raise ExactSplitError(
            "OUT_OF_RANGE", "at most %d items" % MAX_ITEMS, "items")

    subtotals = [0] * len(names)
    item_audits = []
    for i, item in enumerate(items):
        path = "items[%d]" % i
        if not isinstance(item, dict):
            raise ExactSplitError(
                "INVALID_TYPE", "each item must be an object", path)
        _reject_unknown(item, _ITEM_KEYS, path)
        item_name = _check_name(item.get("name"), path + ".name", "item name")
        price = _amount_cents(item, exponent, path)
        shared = item.get("shared_by")
        weights = [Fraction(0)] * len(names)
        if isinstance(shared, list):
            if not shared:
                raise ExactSplitError(
                    "EMPTY_INPUT",
                    "shared_by must name at least one participant",
                    path + ".shared_by")
            listed = set()
            for j, raw in enumerate(shared):
                who = _check_name(raw, "%s.shared_by[%d]" % (path, j),
                                  "participant name")
                if who not in index:
                    raise ExactSplitError(
                        "UNKNOWN_PARTICIPANT",
                        "%r is not in participants" % who,
                        "%s.shared_by[%d]" % (path, j))
                if who in listed:
                    raise ExactSplitError(
                        "DUPLICATE_PARTICIPANT",
                        "%r is listed twice in shared_by" % who,
                        "%s.shared_by[%d]" % (path, j))
                listed.add(who)
                weights[index[who]] = Fraction(1)
        elif isinstance(shared, dict):
            if not shared:
                raise ExactSplitError(
                    "EMPTY_INPUT",
                    "shared_by must name at least one participant",
                    path + ".shared_by")
            for who, raw_weight in shared.items():
                _check_name(who, path + ".shared_by", "participant name")
                if who not in index:
                    raise ExactSplitError(
                        "UNKNOWN_PARTICIPANT",
                        "%r is not in participants" % who,
                        path + ".shared_by")
                weights[index[who]] = parse_weight(
                    raw_weight, "%s.shared_by.%s" % (path, who))
        else:
            raise ExactSplitError(
                "INVALID_TYPE",
                "shared_by must be a list of names or an object of "
                "name -> weight", path + ".shared_by")
        try:
            shares = split_cents(price, weights)
        except ExactSplitError as exc:
            if exc.path is None:
                exc.path = path
            raise
        for k, share in enumerate(shares):
            subtotals[k] += share
        item_audits.append({
            "name": item_name,
            "price_cents": price,
            "price": format_money(price, exponent),
            "shares": {names[k]: shares[k]
                       for k in range(len(names)) if weights[k] != 0
                       or shares[k] != 0},
        })

    subtotal = sum(subtotals)
    tax_total = _charge_total(document.get("tax"), subtotal, exponent,
                              "tax", allow_negative_amount=True)
    tip_total = _charge_total(document.get("tip"), subtotal, exponent,
                              "tip", allow_negative_amount=False)
    discount_total = _charge_total(document.get("discount"), subtotal,
                                   exponent, "discount",
                                   allow_negative_amount=False)
    if tip_total < 0:
        raise ExactSplitError(
            "NEGATIVE_AMOUNT",
            "tip resolves to a negative amount (rate applied to a "
            "negative subtotal); state an explicit amount instead", "tip")
    if discount_total < 0:
        raise ExactSplitError(
            "NEGATIVE_AMOUNT",
            "discount resolves to a negative amount (rate applied to a "
            "negative subtotal); state an explicit amount instead",
            "discount")
    tax_shares = _allocate_charge(tax_total, subtotals, "tax")
    tip_shares = _allocate_charge(tip_total, subtotals, "tip")
    discount_shares = _allocate_charge(discount_total, subtotals, "discount")

    people = []
    for k, name in enumerate(names):
        total = subtotals[k] + tax_shares[k] + tip_shares[k] \
            - discount_shares[k]
        people.append({
            "name": name,
            "subtotal_cents": subtotals[k],
            "tax_cents": tax_shares[k],
            "tip_cents": tip_shares[k],
            "discount_cents": discount_shares[k],
            "total_cents": total,
            "total": format_money(total, exponent),
        })
    grand_total = subtotal + tax_total + tip_total - discount_total
    assert sum(p["total_cents"] for p in people) == grand_total
    return {
        "currency_exponent": exponent,
        "items": item_audits,
        "participants": people,
        "totals": {
            "subtotal_cents": subtotal,
            "tax_cents": tax_total,
            "tip_cents": tip_total,
            "discount_cents": discount_total,
            "grand_total_cents": grand_total,
            "grand_total": format_money(grand_total, exponent),
        },
    }


def split_simple(document):
    """{"total": "10.00", "shares": {"Alice": "1", "Bob": "2"},
        "currency_exponent": 2}  -- one amount, weighted, audited."""
    if not isinstance(document, dict):
        raise ExactSplitError(
            "INVALID_TYPE", "split document must be a JSON object")
    _reject_unknown(document, {"currency_exponent", "total", "total_cents",
                               "shares"}, None)
    exponent = check_exponent(
        document.get("currency_exponent", 2), "currency_exponent")
    total = _amount_cents(document, exponent, "",
                          price_keys=("total", "total_cents"))
    shares = document.get("shares")
    if not isinstance(shares, dict) or not shares:
        raise ExactSplitError(
            "EMPTY_INPUT",
            "shares must be a non-empty object of name -> weight", "shares")
    if len(shares) > MAX_PARTICIPANTS:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "at most %d participants" % MAX_PARTICIPANTS, "shares")
    names, weights = [], []
    for who, raw_weight in shares.items():
        names.append(_check_name(who, "shares", "participant name"))
        weights.append(parse_weight(raw_weight, "shares.%s" % who))
    amounts = split_cents(total, weights)
    return {
        "currency_exponent": exponent,
        "total_cents": total,
        "total": format_money(total, exponent),
        "shares": [{
            "name": names[k],
            "weight": str(weights[k]),
            "amount_cents": amounts[k],
            "amount": format_money(amounts[k], exponent),
        } for k in range(len(names))],
    }
