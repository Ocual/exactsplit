import copy
import unittest

from exactsplit import ExactSplitError, split_bill, split_simple

DINNER = {
    "currency_exponent": 2,
    "participants": ["Alice", "Bob", "Carol"],
    "items": [
        {"name": "Pizza", "price": "20.00",
         "shared_by": ["Alice", "Bob", "Carol"]},
        {"name": "Wine", "price": "15.00",
         "shared_by": {"Alice": "2", "Bob": "1"}},
        {"name": "Salad", "price": "9.99", "shared_by": ["Carol"]},
    ],
    "tax": {"rate_bps": 875},
    "tip": {"rate_bps": 1500},
    "discount": {"amount": "5.00"},
}


class TestDinner(unittest.TestCase):
    def test_hand_computed(self):
        # Subtotal 44.99; tax 8.75% = 3.936625 -> 3.94;
        # tip 15% = 6.7485 -> 6.75; grand 44.99+3.94+6.75-5.00 = 50.68.
        result = split_bill(copy.deepcopy(DINNER))
        self.assertEqual(result["totals"], {
            "subtotal_cents": 4499, "tax_cents": 394, "tip_cents": 675,
            "discount_cents": 500, "grand_total_cents": 5068,
            "grand_total": "50.68"})
        people = {p["name"]: p for p in result["participants"]}
        self.assertEqual(people["Alice"]["total_cents"], 1878)
        self.assertEqual(people["Bob"]["total_cents"], 1314)
        self.assertEqual(people["Carol"]["total_cents"], 1876)
        self.assertEqual(
            sum(p["total_cents"] for p in result["participants"]), 5068)
        for item in result["items"]:
            self.assertEqual(sum(item["shares"].values()),
                             item["price_cents"], item["name"])


class TestBillRules(unittest.TestCase):
    def base(self):
        return {"participants": ["A", "B"],
                "items": [{"name": "X", "price": "10.00",
                           "shared_by": ["A", "B"]}]}

    def test_zero_subtotal_participant_pays_no_tax(self):
        doc = self.base()
        doc["participants"].append("C")  # ordered nothing
        doc["tax"] = {"rate_bps": 1000}
        result = split_bill(doc)
        carol = result["participants"][2]
        self.assertEqual(carol["total_cents"], 0)

    def test_refund_item_and_tax_credit(self):
        doc = {"participants": ["A", "B"],
               "items": [{"name": "Meal", "price": "20.00",
                          "shared_by": ["A", "B"]},
                         {"name": "Void", "price": "-20.00",
                          "shared_by": ["A", "B"]}]}
        result = split_bill(doc)
        self.assertEqual(result["totals"]["grand_total_cents"], 0)

    def test_discount_exceeding_subtotal_conserves(self):
        doc = self.base()
        doc["discount"] = {"amount": "12.00"}
        result = split_bill(doc)
        self.assertEqual(result["totals"]["grand_total_cents"], -200)
        self.assertEqual(
            [p["total_cents"] for p in result["participants"]], [-100, -100])

    def test_empty_items_zero_bill(self):
        result = split_bill({"participants": ["A"], "items": []})
        self.assertEqual(result["totals"]["grand_total_cents"], 0)
        self.assertEqual(result["participants"][0]["total"], "0.00")

    def test_exponent_zero_currency(self):
        doc = {"currency_exponent": 0, "participants": ["A", "B", "C"],
               "items": [{"name": "Ramen", "price": "1000",
                          "shared_by": ["A", "B", "C"]}]}
        result = split_bill(doc)
        self.assertEqual(
            [p["total"] for p in result["participants"]],
            ["334", "333", "333"])

    def test_unicode_names(self):
        doc = {"participants": ["小明", "🎉"],
               "items": [{"name": "火锅", "price": "10.01",
                          "shared_by": ["小明", "🎉"]}]}
        result = split_bill(doc)
        self.assertEqual(
            sum(p["total_cents"] for p in result["participants"]), 1001)


class TestBillErrors(unittest.TestCase):
    def assert_code(self, doc, code):
        with self.assertRaises(ExactSplitError) as ctx:
            split_bill(doc)
        self.assertEqual(ctx.exception.code, code, ctx.exception.message)

    def test_not_an_object(self):
        self.assert_code([], "INVALID_TYPE")
        self.assert_code(None, "INVALID_TYPE")
        self.assert_code("bill", "INVALID_TYPE")

    def test_unknown_fields_rejected(self):
        self.assert_code({"participants": ["A"], "items": [],
                          "currancy": "USD"}, "UNKNOWN_FIELD")
        self.assert_code(
            {"participants": ["A"], "items": [
                {"name": "X", "price": "1.00", "shared_by": ["A"],
                 "qty": 2}]}, "UNKNOWN_FIELD")

    def test_participant_problems(self):
        self.assert_code({"participants": [], "items": []}, "EMPTY_INPUT")
        self.assert_code({"participants": ["A", "A"], "items": []},
                         "DUPLICATE_PARTICIPANT")
        self.assert_code({"participants": [""], "items": []}, "EMPTY_INPUT")
        self.assert_code({"participants": ["  "], "items": []}, "EMPTY_INPUT")
        self.assert_code({"participants": [42], "items": []}, "INVALID_TYPE")
        self.assert_code({"participants": ["A\x00B"], "items": []},
                         "INVALID_NAME")

    def test_item_problems(self):
        base = {"participants": ["A"]}
        self.assert_code({**base, "items": [
            {"name": "X", "shared_by": ["A"]}]}, "INVALID_AMOUNT")
        self.assert_code({**base, "items": [
            {"name": "X", "price": "1.00", "price_cents": 100,
             "shared_by": ["A"]}]}, "INVALID_AMOUNT")
        self.assert_code({**base, "items": [
            {"name": "X", "price": "1.00", "shared_by": []}]}, "EMPTY_INPUT")
        self.assert_code({**base, "items": [
            {"name": "X", "price": "1.00", "shared_by": ["B"]}]},
            "UNKNOWN_PARTICIPANT")
        self.assert_code({**base, "items": [
            {"name": "X", "price": "1.00", "shared_by": ["A", "A"]}]},
            "DUPLICATE_PARTICIPANT")
        self.assert_code({**base, "items": [
            {"name": "X", "price": "1.00", "shared_by": {"A": "0"}}]},
            "ZERO_WEIGHTS")
        self.assert_code({**base, "items": [
            {"name": "X", "price_cents": True, "shared_by": ["A"]}]},
            "INVALID_TYPE")

    def test_charge_problems(self):
        base = {"participants": ["A"], "items": [
            {"name": "X", "price": "10.00", "shared_by": ["A"]}]}
        self.assert_code({**base, "tax": {"rate_bps": -5}}, "OUT_OF_RANGE")
        self.assert_code({**base, "tax": {"rate_bps": 875,
                                          "amount": "1.00"}},
                         "INVALID_AMOUNT")
        self.assert_code({**base, "tip": {"amount": "-1.00"}},
                         "NEGATIVE_AMOUNT")
        self.assert_code({**base, "discount": {"amount": "-1.00"}},
                         "NEGATIVE_AMOUNT")
        self.assert_code({**base, "tax": {"rate_bps": 999999}},
                         "OUT_OF_RANGE")

    def test_ambiguous_charge_allocation(self):
        # Items cancel to zero but a fixed tax remains: no proportional
        # basis exists, so this must be refused, not guessed.
        doc = {"participants": ["A", "B"],
               "items": [{"name": "X", "price": "10.00", "shared_by": ["A"]},
                         {"name": "Y", "price": "-10.00", "shared_by": ["B"]}],
               "tax": {"amount": "1.00"}}
        self.assert_code(doc, "AMBIGUOUS_ALLOCATION")


class TestSplitSimple(unittest.TestCase):
    def test_weighted(self):
        result = split_simple({"total": "10.00",
                               "shares": {"A": "1", "B": "2"}})
        self.assertEqual([s["amount_cents"] for s in result["shares"]],
                         [333, 667])

    def test_errors(self):
        for doc in [{"shares": {"A": "1"}},
                    {"total": "1.00", "shares": {}},
                    {"total": "1.00", "shares": {"A": "-1"}},
                    {"total": "1.00", "shares": {"A": "1"}, "extra": 1}]:
            with self.assertRaises(ExactSplitError, msg=repr(doc)):
                split_simple(doc)


if __name__ == "__main__":
    unittest.main()
