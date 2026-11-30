"""Tests du journal de crédits : libellés, sens et soldes après opération."""
import os
import unittest
from unittest.mock import patch

import credit_ledger


class Row:
    def __init__(self, id, amount, reason, match_id=None):
        self.id = id
        self.amount = amount
        self.reason = reason
        self.match_id = match_id
        self.created_at = None


class ReasonLabelTests(unittest.TestCase):
    def test_known_reasons_are_translated(self):
        self.assertEqual(credit_ledger.reason_label("prediction"), "Analyse de match")
        self.assertEqual(credit_ledger.reason_label("coupon"), "Génération de coupon")
        self.assertEqual(credit_ledger.reason_label("admin_grant"), "Crédits ajoutés")
        self.assertEqual(credit_ledger.reason_label("admin_custom_grant"), "Offre personnalisée")
        self.assertEqual(credit_ledger.reason_label("admin_revoke"), "Crédits retirés")

    def test_promo_reason_is_readable(self):
        self.assertEqual(credit_ledger.reason_label("promo_3credits_20261124"),
                         "Bonus promotionnel")

    def test_unknown_reason_never_breaks(self):
        self.assertEqual(credit_ledger.reason_label("autre_chose"), "Autre chose")
        self.assertEqual(credit_ledger.reason_label(""), "Opération sur le solde")
        self.assertEqual(credit_ledger.reason_label(None), "Opération sur le solde")


class DirectionTests(unittest.TestCase):
    def test_sign_decides_direction(self):
        self.assertEqual(credit_ledger.direction_for(-1), "debit")
        self.assertEqual(credit_ledger.direction_for(10), "credit")
        self.assertEqual(credit_ledger.direction_for(0), "neutral")
        self.assertEqual(credit_ledger.direction_for("bad"), "neutral")


class LowCreditTests(unittest.TestCase):
    def test_default_threshold_is_two(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CREDITS_LOW_THRESHOLD", None)
            state = credit_ledger.low_credit_state(2)
        self.assertEqual(state["threshold"], 2)
        self.assertTrue(state["low"])
        self.assertFalse(state["exhausted"])

    def test_one_remaining_is_low_but_not_exhausted(self):
        state = credit_ledger.low_credit_state(1, threshold=2)
        self.assertTrue(state["low"])
        self.assertFalse(state["exhausted"])

    def test_zero_is_exhausted(self):
        state = credit_ledger.low_credit_state(0, threshold=2)
        self.assertTrue(state["low"])
        self.assertTrue(state["exhausted"])

    def test_negative_balance_is_clamped(self):
        state = credit_ledger.low_credit_state(-4, threshold=2)
        self.assertEqual(state["balance"], 0)
        self.assertTrue(state["exhausted"])

    def test_environment_overrides_threshold(self):
        with patch.dict(os.environ, {"CREDITS_LOW_THRESHOLD": "1"}):
            self.assertEqual(credit_ledger.low_credit_threshold(), 1)
        with patch.dict(os.environ, {"CREDITS_LOW_THRESHOLD": "abc"}):
            self.assertEqual(credit_ledger.low_credit_threshold(), 2)


class BalancesAfterTests(unittest.TestCase):
    def test_full_history_is_walked_backwards(self):
        amounts = [-2, -1, -1, 10]
        self.assertEqual(credit_ledger.balances_after(amounts, 6),
                         [6, 8, 9, 10])

    def test_second_page_uses_newer_total(self):
        # Page 2 : la somme des opérations plus récentes vaut -3.
        self.assertEqual(credit_ledger.balances_after([-1, 10], 6, -3), [9, 10])

    def test_balance_never_goes_negative(self):
        self.assertEqual(credit_ledger.balances_after([-5], 2), [2])

    def test_empty_history(self):
        self.assertEqual(credit_ledger.balances_after([], 4), [])


class SerializeTests(unittest.TestCase):
    def test_transaction_payload(self):
        payload = credit_ledger.serialize_transaction(Row(7, -1, "prediction", "m-1"), 4)
        self.assertEqual(payload["amount"], -1)
        self.assertEqual(payload["direction"], "debit")
        self.assertEqual(payload["reason_label"], "Analyse de match")
        self.assertEqual(payload["balance_after"], 4)
        self.assertEqual(payload["match_id"], "m-1")


if __name__ == "__main__":
    unittest.main()
