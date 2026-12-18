"""Command-line interface.

    python -m exactsplit bill  [file|-]   itemized bill JSON -> audit JSON
    python -m exactsplit split [file|-]   {"total": ..., "shares": {...}}
    python -m exactsplit money <amount> [--exponent N]
                                          validate + canonicalize an amount

Input defaults to stdin. Exit codes: 0 success, 2 any input/usage error
(reported as one JSON object on stderr, never a traceback), 1 only for
an internal error we did not anticipate. Hostile-input limits: at most
1 MiB of input, duplicate JSON keys rejected, JSON floats and the
non-standard NaN/Infinity literals rejected (amounts are strings or
integers, exactly), integers capped at 1000 digits, nesting depth
capped by the parser and reported, invalid UTF-8 reported.
"""

import json
import sys

from .bill import split_bill, split_simple
from .errors import ExactSplitError
from .money import format_money, parse_money

MAX_INPUT_BYTES = 1024 * 1024
MAX_INT_DIGITS = 1000

USAGE = """usage:
  python -m exactsplit bill  [file|-]    itemized bill JSON -> audit JSON
  python -m exactsplit split [file|-]    {"total": "10.00", "shares": {"Alice": "1"}}
  python -m exactsplit money <amount> [--exponent N]
  python -m exactsplit --help
Input defaults to stdin. Errors are JSON on stderr with exit code 2.
"""


def _reject_float(text):
    raise ExactSplitError(
        "INVALID_TYPE",
        "JSON number %s is not exact; write amounts as strings "
        "(\"12.34\") and weights as strings (\"1.5\", \"3/2\")" % text[:40])


def _reject_constant(text):
    raise ExactSplitError(
        "INVALID_JSON", "%s is not valid JSON" % text)


def _parse_int(text):
    if len(text.lstrip("-")) > MAX_INT_DIGITS:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "integer exceeds %d digits" % MAX_INT_DIGITS)
    return int(text)


def _no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ExactSplitError(
                "DUPLICATE_KEY",
                "duplicate JSON key %r; refusing to guess which value "
                "was meant" % key[:40])
        obj[key] = value
    return obj


def load_document(raw):
    """Decode strict JSON from bytes. Raises ExactSplitError."""
    if len(raw) > MAX_INPUT_BYTES:
        raise ExactSplitError(
            "OUT_OF_RANGE",
            "input exceeds %d bytes" % MAX_INPUT_BYTES)
    if raw.strip() == b"":
        raise ExactSplitError("EMPTY_INPUT", "input is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExactSplitError(
            "INVALID_ENCODING",
            "input is not valid UTF-8 (byte %d)" % exc.start)
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
            parse_int=_parse_int)
    except ExactSplitError:
        raise
    except RecursionError:
        raise ExactSplitError(
            "OUT_OF_RANGE", "JSON nesting is too deep")
    except ValueError as exc:  # json.JSONDecodeError
        raise ExactSplitError("INVALID_JSON", "invalid JSON: %s" % exc)


def _read_input(argv):
    if not argv or argv == ["-"]:
        return sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(argv) == 1 and not argv[0].startswith("-"):
        try:
            with open(argv[0], "rb") as handle:
                return handle.read(MAX_INPUT_BYTES + 1)
        except OSError as exc:
            raise ExactSplitError(
                "IO_ERROR", "cannot read %s: %s" % (argv[0], exc.strerror))
    raise ExactSplitError("USAGE", "expected at most one file argument")


def _emit(payload):
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        sys.stdout.buffer.write(text.encode("utf-8"))
    except BrokenPipeError:
        raise SystemExit(0)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if not argv or argv[0] in ("-h", "--help", "help"):
            sys.stdout.write(USAGE)
            return 0 if argv else 2
        command, rest = argv[0], argv[1:]
        if command == "bill":
            _emit(split_bill(load_document(_read_input(rest))))
        elif command == "split":
            _emit(split_simple(load_document(_read_input(rest))))
        elif command == "money":
            exponent = 2
            args = list(rest)
            if "--exponent" in args:
                pos = args.index("--exponent")
                if pos + 1 >= len(args):
                    raise ExactSplitError(
                        "USAGE", "--exponent needs a value")
                try:
                    exponent = int(args[pos + 1])
                except ValueError:
                    raise ExactSplitError(
                        "USAGE", "--exponent must be an integer")
                del args[pos:pos + 2]
            if len(args) != 1:
                raise ExactSplitError(
                    "USAGE", "money needs exactly one amount argument")
            minor = parse_money(args[0], exponent)
            _emit({"amount": format_money(minor, exponent),
                   "minor_units": minor,
                   "currency_exponent": exponent})
        else:
            raise ExactSplitError(
                "USAGE", "unknown command %r\n%s" % (command, USAGE))
        return 0
    except ExactSplitError as exc:
        sys.stderr.write(json.dumps(exc.to_dict(), ensure_ascii=False)
                         + "\n")
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
