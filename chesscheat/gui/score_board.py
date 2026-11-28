"""Tk mirror with move scores printed on each legal destination."""

import tkinter as tk

from chesscheat import board
from chesscheat.gui.background_runner import BackgroundRunner
from chesscheat.gui.mirror_board import MirrorBoardWindow


class ScoreBoard(MirrorBoardWindow):
    """Reuse the mirror canvas, square mapping and orientation."""

    def __init__(self, root, white, cell, click, arrange, watch):
        self._root, self._cell, self.bottom_white = root, cell, white
        self._selected = self._last_move = None
        self._board_map, self.scores = {}, {}
        self._root.title("Piece scores · offline chess")
        self._root.resizable(False, False)
        self._runner = BackgroundRunner(root.after)
        self._canvas = tk.Canvas(
            root, width=8 * cell, height=8 * cell, highlightthickness=0
        )
        self._canvas.pack()
        pressed = []

        def press(event):
            pressed[:] = [self._square_at(event.x, event.y)]

        def release(event):
            square = self._square_at(event.x, event.y)
            if pressed and pressed.pop() == square and square:
                click(square)

        self._canvas.bind("<ButtonPress-1>", press)
        self._canvas.bind("<ButtonRelease-1>", release)
        self._status = tk.Label(
            root, anchor="w", wraplength=8 * cell - 16, justify="left", height=2, padx=8
        )
        self._status.pack(fill="x")
        self.timings = tk.StringVar(root)
        tk.Label(
            root,
            textvariable=self.timings,
            justify="left",
            anchor="w",
            padx=8,
            height=3,
            font=("Helvetica", 11),
        ).pack(fill="x")
        bar = tk.Frame(root)
        bar.pack(pady=(0, 6))
        self.watch = tk.BooleanVar(root, value=True)
        tk.Checkbutton(
            bar,
            text="Watch app",
            variable=self.watch,
            command=lambda: watch(self.watch.get()),
        ).pack(side="left")
        tk.Button(bar, text="Arrange windows", command=arrange).pack(side="left")

    def _draw(self):
        super()._draw()
        if not self.scores:
            return
        destinations = {}
        for uci, value in self.scores.items():
            dest = uci[2:4]
            destinations[dest] = max(destinations.get(dest, -1.0), value)
        best = max(destinations.values())
        c = self._cell
        for square, value in destinations.items():
            row, col = board.cell_of(*board.parse_square(square), self.bottom_white)
            x, y = col * c, row * c
            color = "#116049" if value == best else "#273b4a"
            if value == best:
                self._canvas.create_rectangle(
                    x + 2, y + 2, x + c - 2, y + c - 2, outline=color, width=4
                )
            self._canvas.create_rectangle(
                x + c - 40, y + c - 20, x + c - 2, y + c - 2, fill=color, outline=""
            )
            self._canvas.create_text(
                x + c - 21,
                y + c - 11,
                text=f"{value:.2f}",
                fill="white",
                font=("Helvetica", 10, "bold"),
            )

    def promotion(self, moves, scores):
        """Pick a promotion explicitly, showing every available value."""
        dialog = tk.Toplevel(self._root)
        dialog.title("Choose promotion")
        chosen = []
        for m in moves:
            label = {"q": "Queen", "r": "Rook", "b": "Bishop", "n": "Knight"}[m[4]]
            if m in scores:
                label += f"   {scores[m]:.3f}"

            def select(move=m):
                chosen.append(move)
                dialog.destroy()

            tk.Button(dialog, text=label, command=select).pack(fill="x")
        dialog.transient(self._root)
        dialog.grab_set()
        self._root.wait_window(dialog)
        return chosen[0] if chosen else None
