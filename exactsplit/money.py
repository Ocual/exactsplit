"""Strict money parsing/formatting in integer minor units.

Grammar (exponent = number of fractional digits, e.g. 2 for USD cents):

    money   := "-"? integer ("." fraction)?
    integer := "0" | [1-9][0-9]* | [1-9][0-9]{0,2} ("," [0-9]{3})+
    fraction:= [0-9]{1,exponent}        (absent entirely when exponent == 0)

Deliberately rejected as ambiguous or non-canonical: a leading "+",
surrounding/internal whitespace, currency symbols or codes, exponent
notation ("1e3"), underscores, a bare "." or trailing ".", ".5" (no
integer part), leading zeros ("001.00"), misplaced grouping commas
("12,34.00" -- a comma is a decimal separator in much of the world, so
guessing would be wrong), more fractional digits than the exponent
("1.234" at exponent 2 -- silently rounding money is how cents vanish),
and negative zero ("-0.00").
"""

import re

from .errors import ExactSplitError

MAX_DIGITS = 1000  # bound on total digits, so hostile input cannot force
# unbounded big-integer work. 1000 digits is far beyond any real amount.
MIN_EXPONENT = 0
MAX_EXPONENT = 6

_INT_PART = r"(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)"
_MONEY_RE = re.compile(r"^(-?)(" + _INT_PART + r")(?:\.([0-9]+))?$")


def check_exponent(exponent, path=None):
    if isinstance(exponent, bool) or not isinstance(exponent, int):
        raise ExactSplitError(
            "INVALID_TYPE", "currency_exponent must be an integer", path)
    if not MIN_EXPONENT <= exponent <= MAX_EXPONENT:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "currency_exponent must be between %d and %d"
            % (MIN_EXPONENT, MAX_EXPONENT), path)
    return exponent


def parse_money(text, exponent=2, path=None):
    """Parse a money string to integer minor units. Raises ExactSplitError."""
    check_exponent(exponent, path)
    if not isinstance(text, str):
        raise ExactSplitError(
            "INVALID_TYPE",
            "money amount must be a string like \"12.34\", not %s; "
            "JSON numbers are rejected because binary floats cannot "
            "represent most decimal amounts exactly" % type(text).__name__,
            path)
    if text == "":
        raise ExactSplitError("EMPTY_INPUT", "money amount is empty", path)
    match = _MONEY_RE.match(text)
    if match is None:
        raise ExactSplitError(
            "INVALID_MONEY",
            "%r is not a canonical money amount (expected e.g. \"12.34\", "
            "\"-5\", \"1,234.56\"; no symbols, spaces, '+' sign, exponent "
            "notation, leading zeros, or misplaced commas)" % _preview(text),
            path)
    sign, int_part, frac_part = match.groups()
    if frac_part is not None:
        if exponent == 0:
            raise ExactSplitError(
                "INVALID_MONEY",
                "%r has a fractional part but this currency has exponent 0"
                % _preview(text), path)
        if len(frac_part) > exponent:
            raise ExactSplitError(
                "TOO_MANY_DECIMALS",
                "%r has %d fractional digits, more than the currency "
                "exponent %d; refusing to round silently"
                % (_preview(text), len(frac_part), exponent), path)
    digits = int_part.replace(",", "")
    if len(digits) + (len(frac_part) if frac_part else 0) > MAX_DIGITS:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "money amount exceeds %d digits" % MAX_DIGITS, path)
    minor = int(digits) * (10 ** exponent)
    if frac_part:
        minor += int(frac_part.ljust(exponent, "0"))
    if sign:
        if minor == 0:
            raise ExactSplitError(
                "INVALID_MONEY", "negative zero is not a canonical amount",
                path)
        minor = -minor
    return minor


def format_money(minor, exponent=2):
    """Format integer minor units canonically: no grouping commas, exactly
    `exponent` fractional digits (none when exponent == 0). Round-trips
    through parse_money."""
    check_exponent(exponent)
    if isinstance(minor, bool) or not isinstance(minor, int):
        raise ExactSplitError(
            "INVALID_TYPE", "minor units must be an integer")
    sign = "-" if minor < 0 else ""
    digits = str(abs(minor))
    if exponent == 0:
        return sign + digits
    digits = digits.rjust(exponent + 1, "0")
    return "%s%s.%s" % (sign, digits[:-exponent], digits[-exponent:])


def _preview(text):
    return text if len(text) <= 40 else text[:37] + "..."
