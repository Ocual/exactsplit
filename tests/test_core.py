import random
import unittest
from fractions import Fraction

from exactsplit import ExactSplitError, parse_weight, split_cents
from exactsplit.core import round_half_away


class TestSplitKnown(unittest.TestCase):
    def test_equal_three_ways(self):
        self.assertEqual(split_cents(1000, [Fraction(1)] * 3),
                         [334, 333, 333])

    def test_weighted(self):
        self.assertEqual(
            split_cents(100, [Fraction(1), Fraction(2), Fraction(3)]),
            [17, 33, 50])

    def test_zero_weight_gets_zero(self):
        self.assertEqual(
            split_cents(101, [Fraction(1), Fraction(0), Fraction(1)]),
            [51, 0, 50])

    def test_zero_total(self):
        self.assertEqual(split_cents(0, [Fraction(1), Fraction(2)]), [0, 0])
        self.assertEqual(split_cents(0, [Fraction(0), Fraction(0)]), [0, 0])

    def test_negative_total_mirrors_positive(self):
        pos = split_cents(100, [Fraction(1)] * 3)
        neg = split_cents(-100, [Fraction(1)] * 3)
        self.assertEqual(neg, [-x for x in pos])
        self.assertEqual(neg, [-34, -33, -33])

    def test_single_participant(self):
        self.assertEqual(split_cents(-7, [Fraction(5)]), [-7])

    def test_total_smaller_than_participants(self):
        self.assertEqual(split_cents(2, [Fraction(1)] * 5),
                         [1, 1, 0, 0, 0])

    def test_tie_break_is_participant_order(self):
        # Equal remainders: earlier participants win, deterministically.
        for _ in range(5):
            self.assertEqual(split_cents(5, [Fraction(1)] * 4),
                             [2, 1, 1, 1])

    def test_huge_total(self):
        total = 10 ** 60 + 1
        shares = split_cents(total, [Fraction(1), Fraction(1)])
        self.assertEqual(sum(shares), total)
        self.assertEqual(shares, [(total + 1) // 2, total // 2])

    def test_mixed_sign_weights_conserve(self):
        # Internal path: tax over subtotals with a refund.
        shares = split_cents(10, [Fraction(300), Fraction(-100)])
        self.assertEqual(sum(shares), 10)
        self.assertEqual(shares, [15, -5])


class TestSplitErrors(unittest.TestCase):
    def test_no_participants(self):
        with self.assertRaises(ExactSplitError) as ctx:
            split_cents(100, [])
        self.assertEqual(ctx.exception.code, "EMPTY_INPUT")

    def test_all_zero_weights_nonzero_total(self):
        with self.assertRaises(ExactSplitError) as ctx:
            split_cents(100, [Fraction(0), Fraction(0)])
        self.assertEqual(ctx.exception.code, "ZERO_WEIGHTS")

    def test_bool_total_rejected(self):
        with self.assertRaises(ExactSplitError):
            split_cents(True, [Fraction(1)])


class TestSplitProperties(unittest.TestCase):
    def test_conservation_and_fairness_random(self):
        rng = random.Random(20261219)  # fixed seed: reproducible failures
        for trial in range(2000):
            n = rng.randint(1, 12)
            weights = [Fraction(rng.randint(0, 20), rng.randint(1, 7))
                       for _ in range(n)]
            total = rng.randint(-100000, 100000)
            if sum(weights) == 0:
                if total != 0:
                    with self.assertRaises(ExactSplitError):
                        split_cents(total, weights)
                    continue
            shares = split_cents(total, weights)
            self.assertEqual(sum(shares), total, (trial, total, weights))
            weight_sum = sum(weights)
            for share, weight in zip(shares, weights):
                quota = Fraction(total) * weight / weight_sum
                self.assertLess(abs(Fraction(share) - quota), 1,
                                (trial, total, weights, shares))
                if weight == 0:
                    self.assertEqual(share, 0)
            # Determinism: same input, same output.
            self.assertEqual(shares, split_cents(total, weights))

    def test_negative_mirror_property(self):
        rng = random.Random(7)
        for _ in range(500):
            n = rng.randint(1, 8)
            weights = [Fraction(rng.randint(0, 9)) for _ in range(n)]
            if sum(weights) == 0:
                continue
            total = rng.randint(0, 10000)
            self.assertEqual(split_cents(-total, weights),
                             [-s for s in split_cents(total, weights)])


class TestParseWeight(unittest.TestCase):
    def test_accepted(self):
        cases = {0: Fraction(0), 3: Fraction(3), "3": Fraction(3),
                 "1.5": Fraction(3, 2), ".5": Fraction(1, 2),
                 "3/2": Fraction(3, 2), "33.333%": Fraction(33333, 100000),
                 "100%": Fraction(1), "0.1": Fraction(1, 10),
                 "2/4": Fraction(1, 2)}
        for raw, expected in cases.items():
            self.assertEqual(parse_weight(raw), expected, raw)

    def test_rejected(self):
        for raw in ["", "-1", "+1", " 1", "1 ", "1e3", "1/0", "1.5/2",
                    "abc", "1,5", "%", "50%%", "1/2%", None, 1.5, True,
                    -1, [1], {"w": 1}]:
            with self.assertRaises(ExactSplitError, msg=repr(raw)):
                parse_weight(raw)


class TestRoundHalfAway(unittest.TestCase):
    def test_cases(self):
        cases = [(Fraction(5, 2), 3), (Fraction(-5, 2), -3),
                 (Fraction(3, 2), 2), (Fraction(-3, 2), -2),
                 (Fraction(12, 5), 2), (Fraction(-12, 5), -2),
                 (Fraction(13, 5), 3), (Fraction(0), 0),
                 (Fraction(1, 2), 1), (Fraction(-1, 2), -1)]
        for value, expected in cases:
            self.assertEqual(round_half_away(value), expected, value)


if __name__ == "__main__":
    unittest.main()
