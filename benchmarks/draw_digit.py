"""Draw a digit with the mouse and let the FPGA recognize it.

    python -m benchmarks.draw_digit COM6
    python -m benchmarks.draw_digit             # no board: this PC runs the integer reference
"""
import sys

import numpy as np

from benchmarks.digits import Board
from models.digits import DIGITS, PIXELS, infer, load

SIZE, BRUSH = 280, 12           # canvas side and brush radius in screen pixels


def prepare(ink: np.ndarray) -> np.ndarray:
    """Turn a drawing (true where there is ink) into 14x14 pixels of 0..127.

    Like MNIST: the longer side fills 20/28 of the picture and the ink is centered on its mean.
    """
    y, x = np.nonzero(ink)
    if not len(y):
        return np.zeros(PIXELS, np.uint8)
    side = 1.4 * (max(np.ptp(y), np.ptp(x)) + 1)
    edges = [np.linspace(v.mean() - side / 2, v.mean() + side / 2, 15) for v in (y, x)]
    count = np.histogram2d(y, x, edges)[0]
    return np.rint(np.minimum(count / (side / 14) ** 2, 1) * 127).astype(np.uint8).ravel()


def main(port: str | None) -> None:
    import tkinter as tk

    model, images, labels = load()
    ink = np.zeros((SIZE, SIZE), bool)
    row, column = np.ogrid[:SIZE, :SIZE]
    last: tuple[int, int] | None = None
    board: Board | None = None

    root = tk.Tk()
    root.title("NEXUS digit recognizer")
    root.resizable(False, False)
    titles = ("1. Draw one large digit", "2. Shrunk to 14x14 pixels", "3. Ten scores, largest wins")
    paper, seen, bars = (tk.Canvas(root, width=SIZE, height=SIZE, bg="white",
                                   highlightthickness=1, highlightbackground="#7491be")
                         for _ in titles)
    for i, (title, canvas) in enumerate(zip(titles, (paper, seen, bars))):
        tk.Label(root, text=title, font=("Segoe UI", -16, "bold")).grid(row=0, column=i, pady=(12, 4))
        canvas.grid(row=1, column=i, padx=12)
    answer = tk.Label(root, text=" ", font=("Segoe UI", -56, "bold"), fg="#1754ce")
    answer.grid(row=2, column=2)
    status = tk.Label(root, font=("Segoe UI", -15), justify="left", anchor="w")
    status.grid(row=3, column=0, columnspan=3, sticky="w", padx=12, pady=(4, 12))

    def clear() -> None:
        nonlocal last
        ink[:] = False
        last = None
        for canvas in (paper, seen, bars):
            canvas.delete("all")
        answer["text"] = " "
        status["text"] = "Draw one large digit, then press Recognize."

    def draw(event: tk.Event) -> None:
        nonlocal last
        x0, y0 = last or (event.x, event.y)
        for t in np.linspace(0, 1, max(abs(event.x - x0), abs(event.y - y0)) // 4 + 2):
            x, y = x0 + t * (event.x - x0), y0 + t * (event.y - y0)
            ink[(row - y) ** 2 + (column - x) ** 2 <= BRUSH ** 2] = True
        paper.create_line(x0, y0, event.x + 0.1, event.y, width=2 * BRUSH, capstyle="round")
        last = event.x, event.y

    def lift(_: tk.Event) -> None:
        nonlocal last
        last = None

    def recognize(image: np.ndarray) -> None:
        if not image.any():
            status["text"] = "Draw something first."
            return
        seen.delete("all")
        bars.delete("all")
        answer["text"] = " "                        # no old answer beside a new picture
        for i, value in enumerate(image):
            x, y, grey = i % 14 * 20, i // 14 * 20, 255 - 2 * int(value)
            seen.create_rectangle(x, y, x + 20, y + 20, outline="#dde5ee",
                                  fill=f"#{grey:02x}{grey:02x}{grey:02x}")
        status["text"] = "Working..."
        root.update_idletasks()                     # update() would start a second, waiting click
        if board:
            digit, scores, cycles = board.classify(image)
            status["text"] = (f"FPGA: {cycles:,} cycles, {cycles / 12500:.2f} ms of computing. "
                              "Every value matches the PC reference.\n"
                              "The display on the board shows the digit too.")
        else:
            scores = infer(model, image)[1].tolist()
            digit = int(np.argmax(scores))
            status["text"] = "PC reference only. No board is connected."
        scale = 115 / max(1, *map(abs, scores))
        for i, score in enumerate(scores):
            y = 4 + 27 * i
            bars.create_text(12, y + 11, text=str(i), font=("Consolas", -18, "bold"))
            bars.create_rectangle(150, y, 150 + score * scale, y + 21, outline="",
                                  fill="#009579" if i == digit else "#a9c4ee")
        bars.create_line(150, 0, 150, SIZE, fill="#496378")
        answer["text"] = str(digit)

    def example() -> None:
        clear()
        i = np.random.default_rng().integers(len(images))
        paper.create_text(SIZE / 2, SIZE / 2, text=f"MNIST test picture {i}\nlabeled {labels[i]}",
                          font=("Segoe UI", -18), justify="center")
        recognize(images[i])

    buttons = tk.Frame(root)
    for text, action in (("Recognize", lambda: recognize(prepare(ink))), ("Clear", clear),
                         ("Test picture", example)):
        tk.Button(buttons, text=text, command=action, font=("Segoe UI", -16), width=12).pack(
            side="left", padx=6)
    paper.bind("<B1-Motion>", draw)
    paper.bind("<Button-1>", draw)
    paper.bind("<ButtonRelease-1>", lift)

    def progress(done: float) -> None:
        status["text"] = f"Loading the program and weights into the FPGA: {done:.0%}"
        root.update()

    status["text"] = "PC reference only. No board is connected."
    if port:
        import serial

        link = serial.Serial(port, 115200, timeout=1)
        link.reset_input_buffer()
        board = Board(link, model, progress=progress)
        status["text"] = "Ready. Draw a digit and press Recognize."
    root.report_callback_exception = lambda kind, error, trace: status.config(
        text=f"Error: {error}\nClose this window, check the board and start again.")
    buttons.grid(row=2, column=0, columnspan=2)     # only now, so no picture is sent while loading
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
