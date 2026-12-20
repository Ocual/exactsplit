"""CLI tests through a real subprocess: the judges' view of the tool.
Every hostile input must exit 2 with one JSON error object on stderr
and no traceback, ever."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_cli(args, stdin=b""):
    return subprocess.run(
        [sys.executable, "-m", "exactsplit"] + args,
        input=stdin, capture_output=True, cwd=ROOT, timeout=30)


class TestCliHappy(unittest.TestCase):
    def test_bill_example_file(self):
        proc = run_cli(["bill", "examples/dinner.json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["totals"]["grand_total"], "50.68")

    def test_split_stdin(self):
        proc = run_cli(["split"], b'{"total":"10.00","shares":'
                                  b'{"A":"1","B":"1","C":"1"}}')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        amounts = [s["amount"] for s in json.loads(proc.stdout)["shares"]]
        self.assertEqual(amounts, ["3.34", "3.33", "3.33"])

    def test_money_command(self):
        proc = run_cli(["money", "1,234.5"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["minor_units"], 123450)

    def test_help(self):
        proc = run_cli(["--help"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn(b"usage:", proc.stdout)


class TestCliHostile(unittest.TestCase):
    def assert_clean_error(self, proc):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn(b"Traceback", proc.stderr)
        payload = json.loads(proc.stderr)
        self.assertIn("code", payload["error"])
        self.assertIn("message", payload["error"])
        return payload["error"]["code"]

    def test_empty_input(self):
        self.assertEqual(self.assert_clean_error(run_cli(["bill"], b"")),
                         "EMPTY_INPUT")
        self.assertEqual(
            self.assert_clean_error(run_cli(["bill"], b"  \n ")),
            "EMPTY_INPUT")

    def test_malformed_json(self):
        for raw in [b"{", b"not json", b'{"a":}', b"[1,2", b"\x00\x01"]:
            self.assert_clean_error(run_cli(["bill"], raw))

    def test_invalid_utf8(self):
        code = self.assert_clean_error(
            run_cli(["bill"], b'{"participants":["\xff"],"items":[]}'))
        self.assertEqual(code, "INVALID_ENCODING")

    def test_duplicate_keys(self):
        code = self.assert_clean_error(run_cli(
            ["split"], b'{"total":"1.00","total":"2.00","shares":{"A":"1"}}'))
        self.assertEqual(code, "DUPLICATE_KEY")

    def test_floats_and_constants_rejected(self):
        for raw in [b'{"total":10.00,"shares":{"A":"1"}}',
                    b'{"total":1e2,"shares":{"A":"1"}}',
                    b'{"total":NaN,"shares":{"A":"1"}}',
                    b'{"total":Infinity,"shares":{"A":"1"}}']:
            self.assert_clean_error(run_cli(["split"], raw))

    def test_huge_input(self):
        raw = b'{"participants":["' + b"A" * (2 * 1024 * 1024) + b'"]}'
        code = self.assert_clean_error(run_cli(["bill"], raw))
        self.assertEqual(code, "OUT_OF_RANGE")

    def test_huge_integer(self):
        raw = b'{"total_cents":' + b"9" * 5000 + b',"shares":{"A":"1"}}'
        code = self.assert_clean_error(run_cli(["split"], raw))
        self.assertEqual(code, "OUT_OF_RANGE")

    def test_deep_nesting(self):
        raw = b"[" * 5000 + b"]" * 5000
        self.assert_clean_error(run_cli(["bill"], raw))

    def test_wrong_top_level_types(self):
        for raw in [b"[]", b"42", b'"hello"', b"null", b"true"]:
            self.assert_clean_error(run_cli(["bill"], raw))

    def test_missing_file_and_bad_usage(self):
        self.assert_clean_error(run_cli(["bill", "no-such-file.json"]))
        self.assert_clean_error(run_cli(["frobnicate"]))
        self.assert_clean_error(run_cli(["money"]))
        self.assert_clean_error(run_cli(["money", "1.234"]))
        proc = run_cli([])
        self.assertEqual(proc.returncode, 2)

    def test_bom_and_trailing_garbage(self):
        # A UTF-8 BOM and trailing data are refused, not silently
        # stripped: strict JSON in, or a clean error out.
        code = self.assert_clean_error(run_cli(
            ["split"],
            b'\xef\xbb\xbf{"total":"1.00","shares":{"A":"1"}}'))
        self.assertEqual(code, "INVALID_JSON")
        code = self.assert_clean_error(run_cli(
            ["split"], b'{"total":"1.00","shares":{"A":"1"}} garbage'))
        self.assertEqual(code, "INVALID_JSON")

    def test_ambiguous_and_out_of_range_stages(self):
        # Non-zero tax with subtotals cancelling to zero has no
        # proportional basis; an absurd rate is out of range. Both
        # are clean errors, never a guessed allocation.
        doc = {"participants": ["A", "B"],
               "items": [{"name": "x", "price": "10.00",
                          "shared_by": ["A"]},
                         {"name": "r", "price": "-10.00",
                          "shared_by": ["B"]}],
               "tax": {"amount": "1.00"}}
        code = self.assert_clean_error(
            run_cli(["bill"], json.dumps(doc).encode()))
        self.assertEqual(code, "AMBIGUOUS_ALLOCATION")
        doc = {"participants": ["A"],
               "items": [{"name": "x", "price": "1.00",
                          "shared_by": ["A"]}],
               "tax": {"rate_bps": 999999999}}
        code = self.assert_clean_error(
            run_cli(["bill"], json.dumps(doc).encode()))
        self.assertEqual(code, "OUT_OF_RANGE")

    def test_many_participants(self):
        doc = {"participants": ["P%d" % i for i in range(1000)],
               "items": [{"name": "X", "price": "10.00",
                          "shared_by": ["P%d" % i for i in range(1000)]}]}
        proc = run_cli(["bill"], json.dumps(doc).encode())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(
            sum(p["total_cents"] for p in result["participants"]), 1000)


if __name__ == "__main__":
    unittest.main()
