"""Offline draggable 2D opponent used by the FENshot desktop test."""

import argparse
import json
import time
import tkinter as tk
from pathlib import Path

import chess
from PIL import ImageTk

from chesscheat.mirror.mirror_game import position_map
from tests.fixtures.generate_boards import THEMES, load_pieces, render_board

TITLE = "Offline 2D chess simulator"


def run(directory, theme, black=False, midgame_fast=False):
    board = chess.Board()
    if midgame_fast:
        for san in ("e3", "e5", "Nf3", "Nc6"):
            board.push_san(san)
    pieces = load_pieces(theme)
    root = tk.Tk()
    root.title(TITLE)
    root.geometry("+15+65")
    root.resizable(False, False)
    canvas = tk.Canvas(root, width=512, height=512, borderwidth=0, highlightthickness=0)
    canvas.pack()
    status = tk.StringVar(root)
    tk.Label(root, textvariable=status, height=2).pack()
    history = []
    photo = None
    origin = None

    def draw():
        nonlocal photo
        image = render_board(position_map(board), pieces, *THEMES[theme])
        if black:
            # Flip square positions, retaining upright piece silhouettes.
            original = image.copy()
            for row in range(8):
                for col in range(8):
                    rect = (64 * col, 64 * row, 64 * (col + 1), 64 * (row + 1))
                    image.paste(original.crop(rect), (64 * (7 - col), 64 * (7 - row)))
        photo = ImageTk.PhotoImage(image)
        canvas.delete("all")
        canvas.create_image(0, 0, image=photo, anchor="nw")
        status.set(f"{theme.title()}  ·  {'White' if board.turn else 'Black'} to move")
        root.update_idletasks()
        x, y = canvas.winfo_rootx(), canvas.winfo_rooty()
        tmp = directory / "state.tmp"
        tmp.write_text(
            json.dumps(
                {"fen": board.fen(), "box": [x, y, x + 512, y + 512], "moves": history}
            )
        )
        tmp.replace(directory / "state.json")

    def push(move):
        board.push(move)
        history.append([move.uci(), time.monotonic()])
        draw()

    def reply():
        if board.is_game_over():
            return
        for name in (
            "e7e5",
            "b8c6",
            "g8f6",
            "f8c5",
            "d7d6",
            "c8g4",
            "e8g8",
            "a7a6",
            "d2d4",
            "b1c3",
            "g1f3",
        ):
            candidate = chess.Move.from_uci(name)
            if candidate in board.legal_moves:
                push(candidate)
                return
        push(next(iter(board.legal_moves)))

    def square(event):
        col, row = event.x // 64, event.y // 64
        if not 0 <= col < 8 or not 0 <= row < 8:
            return None
        return chess.square(7 - col if black else col, row if black else 7 - row)

    def press(event):
        nonlocal origin
        origin = square(event)

    def release(event):
        dest = square(event)
        if origin is None or dest is None or board.turn == black:
            return
        move = chess.Move(origin, dest)
        if move not in board.legal_moves:
            return
        push(move)
        root.after(0 if midgame_fast else 500, reply)

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<ButtonRelease-1>", release)
    root.bind(
        "<Configure>", lambda e: root.after_idle(draw) if e.widget is root else None
    )
    root.after(200, draw)
    if black:
        root.after(1400, reply)
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--theme", choices=THEMES, default="alpha")
    parser.add_argument("--black", action="store_true")
    parser.add_argument("--midgame-fast", action="store_true")
    args = parser.parse_args()
    run(args.directory, args.theme, args.black, args.midgame_fast)
