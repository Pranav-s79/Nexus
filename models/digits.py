"""Digit classifier: 14x14 image, 32 hidden values, ten outputs, all integer.

infer() is the reference that the CPU and MAC must match bit for bit. Train again
from the four MNIST .gz files (needs torch) with

    python -m models.digits fpga/build/mnist
"""
import gzip
import sys
from pathlib import Path
from typing import NamedTuple

import numpy as np

PIXELS, HIDDEN, DIGITS = 196, 32, 10
FILE = Path(__file__).with_suffix(".npz")


class Model(NamedTuple):
    w1: np.ndarray      # int8 [32, 196]
    b1: np.ndarray      # int32 [32], includes the rounding half for the shift
    shift: int
    w2: np.ndarray      # int8 [10, 32]
    b2: np.ndarray      # int32 [10]


def infer(model: Model, images: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return hidden values (0..127) and the ten scores for images of 0..127 pixels."""
    total = images.astype(np.int64) @ model.w1.T.astype(np.int64) + model.b1
    hidden = np.clip(total >> model.shift, 0, 127)
    return hidden, hidden @ model.w2.T.astype(np.int64) + model.b2


def load() -> tuple[Model, np.ndarray, np.ndarray]:
    """Return the trained model and the first 1,000 MNIST test images with labels."""
    data = np.load(FILE)
    model = Model(data["w1"], data["b1"], int(data["shift"]), data["w2"], data["b2"])
    return model, data["images"], data["labels"]


def read_mnist(folder: Path, name: str) -> tuple[np.ndarray, np.ndarray]:
    def raw(kind: str, header: int) -> np.ndarray:
        return np.frombuffer(gzip.decompress((folder / f"{name}-{kind}-ubyte.gz").read_bytes()),
                             np.uint8, offset=header)
    # Average each 2x2 block and halve it: 28x28 pixels of 0..255 become 14x14 of 0..127.
    blocks = raw("images-idx3", 16).reshape(-1, 14, 2, 14, 2).sum((2, 4), dtype=np.int64)
    return (blocks >> 3).reshape(-1, PIXELS).astype(np.uint8), raw("labels-idx1", 8)


def quantize(w1: np.ndarray, b1: np.ndarray, w2: np.ndarray, b2: np.ndarray, shift: int) -> Model:
    """Scale real weights for pixels of 0..127, then round. Only the shift scales sums."""
    s1, s2 = 127 / np.abs(w1).max(), 127 / np.abs(w2).max()
    hidden = s1 * 127 / 2**shift
    return Model(np.rint(w1 * s1).astype(np.int8),
                 (np.rint(b1 * s1 * 127) + 2**(shift - 1)).astype(np.int32), shift,
                 np.rint(w2 * s2).astype(np.int8), np.rint(b2 * s2 * hidden).astype(np.int32))


def accuracy(model: Model, images: np.ndarray, labels: np.ndarray) -> float:
    return float((infer(model, images)[1].argmax(1) == labels).mean())


def train(folder: Path, epochs: int = 30) -> None:
    import torch

    torch.manual_seed(1)
    images, labels = read_mnist(folder, "train")
    x, y = torch.tensor(images / 127, dtype=torch.float32), torch.tensor(labels, dtype=torch.long)
    held = 55000                        # the last 5,000 training images choose the shift
    net = torch.nn.Sequential(torch.nn.Linear(PIXELS, HIDDEN), torch.nn.ReLU(),
                              torch.nn.Linear(HIDDEN, DIGITS))
    optimizer = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=0.02)
    steps = epochs * (held // 128)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, steps)
    for _ in range(epochs):
        order = torch.randperm(held)
        for i in range(held // 128):
            pick = order[128 * i:128 * (i + 1)]
            optimizer.zero_grad()
            torch.nn.functional.cross_entropy(net(x[pick]), y[pick]).backward()
            optimizer.step()
            schedule.step()
    real = [p.detach().numpy().astype(np.float64) for p in net.parameters()]
    model = max((quantize(*real, shift) for shift in range(4, 16)),
                key=lambda m: accuracy(m, images[held:], labels[held:]))
    test, answers = read_mnist(folder, "t10k")
    with torch.no_grad():
        floating = float((net(torch.tensor(test / 127, dtype=torch.float32)).argmax(1).numpy()
                          == answers).mean())
    print(f"shift {model.shift}; 5,000 held-out images: "
          f"integer {accuracy(model, images[held:], labels[held:]):.2%}")
    print(f"10,000 test images: float {floating:.2%}, "
          f"integer {accuracy(model, test, answers):.2%}, "
          f"first 1,000: {accuracy(model, test[:1000], answers[:1000]):.2%}")
    np.savez_compressed(FILE, **model._asdict(), images=test[:1000], labels=answers[:1000])


if __name__ == "__main__":
    train(Path(sys.argv[1]))
