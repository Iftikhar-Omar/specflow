# File: test_greeting.py
# Directory: specflow-reference/demo/tests/
import unittest
from greeting import greeting


class GreetingTests(unittest.TestCase):
    def test_default(self):
        self.assertEqual(greeting(), "Hello, friend!")

    def test_named(self):
        self.assertEqual(greeting("Ada"), "Hello, Ada!")

    def test_trims_whitespace(self):
        self.assertEqual(greeting("  Omar  "), "Hello, Omar!")
