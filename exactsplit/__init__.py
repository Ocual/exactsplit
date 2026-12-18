"""ExactSplit: split money exactly, to the minor unit, with an audit.

Public API:
    split_cents(total, weights)  -- largest-remainder exact split
    parse_weight(value)          -- exact rational weights, no floats
    parse_money(text, exponent)  -- strict money string -> minor units
    format_money(minor, exponent)
    split_bill(document)         -- itemized bill -> audit dict
    split_simple(document)       -- one total, weighted shares -> audit
    ExactSplitError              -- every input failure, with .code/.path
"""

from .bill import split_bill, split_simple
from .core import parse_weight, round_half_away, split_cents
from .errors import ExactSplitError
from .money import format_money, parse_money

__version__ = "0.1.0"
__all__ = [
    "ExactSplitError", "format_money", "parse_money", "parse_weight",
    "round_half_away", "split_bill", "split_cents", "split_simple",
    "__version__",
]
