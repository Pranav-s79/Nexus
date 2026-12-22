import unittest

from models.digits import accuracy, load


class DigitModel(unittest.TestCase):
    def test_stored_model_recognizes_digits(self) -> None:
        # The CPU tests only prove agreement with the reference, which an all-zero model has too.
        self.assertGreaterEqual(accuracy(*load()), 0.95)


if __name__ == "__main__":
    unittest.main()
