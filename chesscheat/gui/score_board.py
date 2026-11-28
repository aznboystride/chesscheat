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
        self.shortlist = False
        self._click = click
        self._root.title("Piece scores · offline chess")
        self._root.resizable(False, False)
        self._runner = BackgroundRunner(root.after)
        self._canvas = tk.Canvas(
            root, width=8 * cell, height=8 * cell, highlightthickness=0
        )
        self._canvas.pack()
        pressed = None

        def press(event, command=False):
            nonlocal pressed
            pressed = (self._square_at(event.x, event.y), command)

        def release(event, command=False):
            nonlocal pressed
            start, pressed = pressed, None
            square = self._square_at(event.x, event.y)
            if start and start[0] == square and square:
                click(square, command or start[1])

        self._canvas.bind("<ButtonPress-1>", press)
        self._canvas.bind("<ButtonRelease-1>", release)
        modifier = (
            "Command" if root.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        )
        self._canvas.bind(f"<{modifier}-ButtonPress-1>", lambda e: press(e, True))
        self._canvas.bind(f"<{modifier}-ButtonRelease-1>", lambda e: release(e, True))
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

        self._candidates = tk.Menubutton(
            bar, text="Candidates", state="disabled", indicatoron=True, relief="raised"
        )
        self._candidate_menu = tk.Menu(self._candidates, tearoff=False)
        self._candidates.configure(menu=self._candidate_menu)
        self._candidates.pack(side="left")

    def set_scores(self, scores, shortlist):
        """Keep every scored origin and promotion available for inspection."""
        if self.shortlist == shortlist and self.scores == scores:
            return
        self.shortlist, self.scores = shortlist, dict(scores)
        self._candidate_menu.delete(0, "end")
        count = len(scores) if shortlist else 0
        self._candidates.configure(
            text=f"Candidates ({count})" if count else "Candidates",
            state="normal" if count else "disabled",
        )
        if shortlist:
            for uci, value in sorted(scores.items(), key=lambda item: -item[1]):
                self._candidate_menu.add_command(
                    label=f"{uci[:2]} → {uci[2:]}     {value:.3f}",
                    command=lambda origin=uci[:2]: self._click(origin, True),
                )

    def _draw(self):
        super()._draw()
        if not self.scores:
            return
        destinations = {}
        for uci, value in self.scores.items():
            origins = destinations.setdefault(uci[2:4], {})
            origin = uci[:2]
            origins[origin] = max(origins.get(origin, -1.0), value)
        best = max(self.scores.values())
        c = self._cell
        for square, origins in destinations.items():
            row, col = board.cell_of(*board.parse_square(square), self.bottom_white)
            x, y = col * c, row * c
            if max(origins.values()) == best:
                self._canvas.create_rectangle(
                    x + 2, y + 2, x + c - 2, y + c - 2, outline="#116049", width=4
                )
            # On a shared destination show the active origin and the strongest
            # alternative. The menu retains every origin and promotion variant.
            labels = sorted(
                origins.items(), key=lambda pair: (pair[0] != self._selected, -pair[1])
            )
            for index, (origin, value) in enumerate(labels[:2]):
                show_origin = self.shortlist
                label = f"{origin} {value:.2f}" if show_origin else f"{value:.2f}"
                width = min(c - 4, 49) if show_origin else 38
                bottom = y + c - 2 - index * 17
                self._canvas.create_rectangle(
                    x + c - 2 - width,
                    bottom - 16,
                    x + c - 2,
                    bottom,
                    fill="#116049" if value == best else "#273b4a",
                    outline="",
                )
                self._canvas.create_text(
                    x + c - 2 - width / 2,
                    bottom - 8,
                    text=label,
                    fill="white",
                    font=("Helvetica", 9 if show_origin else 10, "bold"),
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
