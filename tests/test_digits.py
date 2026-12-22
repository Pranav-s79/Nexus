import unittest

import numpy as np

from benchmarks.draw_digit import prepare
from models.digits import accuracy, load


class DigitModel(unittest.TestCase):
    def test_stored_model_recognizes_digits(self) -> None:
        # The CPU tests only prove agreement with the reference, which an all-zero model has too.
        self.assertGreaterEqual(accuracy(*load()), 0.95)

    def test_drawings_become_pictures_the_model_recognizes(self) -> None:
        model, images, labels = load()
        big = images.reshape(-1, 14, 14).repeat(10, 1).repeat(10, 2) > 40
        for shift in (0, 90):       # the place on the canvas must not matter
            drawings = np.zeros((len(big), 280, 280), bool)
            drawings[:, shift:shift + 140, shift:shift + 140] = big
            pictures = np.stack([prepare(ink) for ink in drawings])
            self.assertGreaterEqual(accuracy(model, pictures, labels), 0.88)
        self.assertEqual(pictures.max(), 127)
        ink = np.zeros((280, 280), bool)
        self.assertFalse(prepare(ink).any())
        ink[100:124, 100:124] = True    # a dot: its cells are not a whole number of pixels
        self.assertEqual(prepare(ink).max(), 127)


if __name__ == "__main__":
    unittest.main()
