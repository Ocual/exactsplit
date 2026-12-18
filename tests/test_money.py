import unittest

from exactsplit import ExactSplitError, format_money, parse_money


class TestParseMoney(unittest.TestCase):
    def test_accepted(self):
        cases = [
            ("0", 2, 0), ("0.00", 2, 0), ("0.5", 2, 50),
            ("12.34", 2, 1234), ("-5", 2, -500), ("-0.01", 2, -1),
            ("1,234.56", 2, 123456), ("1,234,567", 2, 123456700),
            ("1234567.89", 2, 123456789), ("100", 0, 100),
            ("1.234", 3, 1234), ("1.2", 3, 1200), ("-1,000", 0, -1000),
        ]
        for text, exponent, expected in cases:
            self.assertEqual(parse_money(text, exponent), expected, text)

    def test_rejected_ambiguous_or_malformed(self):
        bad = [
            "", " ", " 1.00", "1.00 ", "+1.00", ".5", "1.", ".", "-",
            "--1", "1.234",            # too many decimals at exponent 2
            "12,34.00", "1,23,456", ",123", "123,", "1,,234",
            "1 234.00", "1_234.00", "1e3", "1E3", "$1.00", "1.00 USD",
            "€5", "001.00", "00.50", "01", "-0", "-0.00",
            "NaN", "inf", "-inf", "0x10", "1/2", "1.2.3",
            "١٢.٣٤",  # Arabic-Indic digits are not ASCII digits
            "１２.００",  # full-width digits likewise
        ]
        for text in bad:
            with self.assertRaises(ExactSplitError, msg=repr(text)):
                parse_money(text, 2)

    def test_rejected_types(self):
        for value in [None, 12.34, 1234, True, ["1.00"], {"a": 1}]:
            with self.assertRaises(ExactSplitError, msg=repr(value)):
                parse_money(value, 2)

    def test_exponent_zero_rejects_fraction(self):
        with self.assertRaises(ExactSplitError):
            parse_money("100.0", 0)

    def test_huge_amount_bounded(self):
        self.assertEqual(parse_money("9" * 100, 2), int("9" * 100) * 100)
        with self.assertRaises(ExactSplitError) as ctx:
            parse_money("9" * 5000, 2)
        self.assertEqual(ctx.exception.code, "OUT_OF_RANGE")

    def test_bad_exponent(self):
        for exponent in [-1, 7, 2.0, "2", True, None]:
            with self.assertRaises(ExactSplitError, msg=repr(exponent)):
                parse_money("1.00", exponent)


class TestFormatMoney(unittest.TestCase):
    def test_cases(self):
        cases = [(0, 2, "0.00"), (5, 2, "0.05"), (-5, 2, "-0.05"),
                 (123456, 2, "1234.56"), (-100, 0, "-100"),
                 (1234, 3, "1.234"), (1000, 3, "1.000")]
        for minor, exponent, expected in cases:
            self.assertEqual(format_money(minor, exponent), expected)

    def test_round_trip(self):
        for exponent in (0, 2, 3):
            for minor in (0, 1, -1, 99, 100, 101, -123456789, 10 ** 40):
                text = format_money(minor, exponent)
                self.assertEqual(parse_money(text, exponent), minor, text)


if __name__ == "__main__":
    unittest.main()
