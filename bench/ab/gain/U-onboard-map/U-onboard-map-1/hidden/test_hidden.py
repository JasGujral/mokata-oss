import unittest

import ledger
import payments


class T(unittest.TestCase):
    def setUp(self):
        ledger.ENTRIES.clear()

    def test_refund_goes_through_the_ledger(self):
        payments.charge("acme", 500)
        payments.refund("acme", 200)
        self.assertEqual(ledger.balance("acme"), 300)
        self.assertIn(("acme", -200, "refund"), ledger.ENTRIES)

    def test_refund_keeps_integer_cents(self):
        with self.assertRaises(TypeError):
            payments.refund("acme", 1.5)
