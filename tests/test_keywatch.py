import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
from keywatch import Edge  # noqa: E402


class EdgeTest(unittest.TestCase):
    def test_two_presses(self):
        e = Edge()
        self.assertTrue(e.press(10.0))
        e.release(10.1)
        self.assertTrue(e.press(11.0))

    def test_hold_and_repeat(self):
        e = Edge()
        self.assertTrue(e.press(1.0))
        self.assertFalse(e.press(1.5, repeat=True))
        self.assertFalse(e.press(1.6))

    def test_bounce(self):
        e = Edge()
        e.press(1.0)
        e.release(1.05)
        self.assertFalse(e.press(1.1))

    def test_lost_release(self):
        e = Edge()
        e.press(1.0)
        self.assertTrue(e.press(5.0))


if __name__ == "__main__":
    unittest.main()
