import unittest

from modules.job import transform
from validation import validate


class Inventory(unittest.TestCase):
    def test_legacy(self):
        self.assertEqual(transform([{"schema": 1, "count": 3}]), 3)

    def test_mixed(self):
        rows = [{"schema": 1, "count": 2}, {"schema": 2, "units": 9}]
        self.assertEqual(transform(rows), 11)
        self.assertTrue(validate(rows, transform(rows)))
        self.assertFalse(validate(rows, 2))

    def test_invalid(self):
        self.assertFalse(validate([{"schema": 2}], 0))
        self.assertFalse(validate([], 0))
