"""Unattended FENshot end-to-end test against a separate local 2D window."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

import chess

from chesscheat import piece_scores_app as app
from chesscheat.gui import dialogs
from chesscheat.mirror.mirror_game import position_map
from tests.fenshot_simulator import TITLE


def run(directory, theme, hold, midgame_fast=False, candidates=False):
    sim = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "tests.fenshot_simulator",
            str(directory),
            "--theme",
            theme,
            *(["--midgame-fast"] if midgame_fast else []),
        ]
    )

    def state():
        return json.loads((directory / "state.json").read_text())

    def caption(message):
        (directory / "caption.tmp").write_text(
            json.dumps({"caption": message, "pid": os.getpid(), "simulator": sim.pid})
        )
        (directory / "caption.tmp").replace(directory / "caption.json")

    errors = []
    measurements = []

    class Driven(app.ScoreSession):
        def __init__(self, *args):
            super().__init__(*args)
            self.stage = "cover" if midgame_fast else "select"
            self.index = 2 if midgame_fast else 0
            self.deadline = time.monotonic() + 35
            self.root.after(40, self.tick)

        def click(self, square, command=False):
            canvas = self.view._canvas
            x, y = self.view.square_position(square)
            where = {
                "x": int(x - canvas.winfo_rootx()),
                "y": int(y - canvas.winfo_rooty()),
            }
            prefix = "Command-" if command else ""
            canvas.event_generate(f"<{prefix}ButtonPress-1>", **where)
            canvas.event_generate(f"<{prefix}ButtonRelease-1>", **where)

        def tick(self):
            try:
                if time.monotonic() > self.deadline:
                    raise TimeoutError(
                        f"{self.stage}: {self.view._status.cget('text')}"
                    )
                if self.game.ready:
                    self.step()
            except Exception as exc:  # noqa: BLE001 - propagate Tk failures to test process
                errors.append(exc)
                self.close()
                return
            if self.stage != "done":
                self.root.after(10, self.tick)

        def step(self):
            game = self.game.game
            moves = ("e2e3", "g1f3", "f1c4", "e1g1", "d2d4")
            if self.stage == "cover":
                x, y, right, bottom = state()["box"]
                self.cover = tk.Toplevel(self.root)
                self.cover.overrideredirect(True)
                self.cover.configure(bg="#777777")
                self.cover.geometry(f"{right - x}x{bottom - y}+{x}+{y}")
                self.cover.attributes("-topmost", True)
                self.stage = "uncover"
                return
            if self.stage == "uncover":
                if not self.scan_warning:
                    return
                assert not game.move_stack and game.fen() == state()["fen"]
                self.cover.destroy()
                self.stage = "recover"
                return
            if self.stage == "recover":
                if self.scan_warning:
                    return
                self.stage = "select"
            if self.stage == "finish":
                if time.monotonic() > self.until:
                    self.stage = "done"
                    self.close()
                return
            if self.stage == "reply":
                if game.turn != chess.WHITE:
                    return
                truth = state()
                assert game.fen() == truth["fen"]
                self.index += 1
                if self.index == len(moves):
                    caption("The simulator and mirror agree on all 64 squares.")
                    self.stage = "finish"
                    self.until = time.monotonic() + max(0.5, hold)
                    return
                self.stage = "select"
            move = moves[self.index]
            if self.stage == "select":
                assert game.fen() == state()["fen"]
                assert chess.Move.from_uci(move) in game.legal_moves
                if candidates and not self.index:
                    # Compare multiple pieces, including two origins sharing c3.
                    for square in (
                        "e2",
                        "e5",
                        "e3",
                        "e4",
                        "g1",
                        "f3",
                        "b1",
                        "c3",
                        "c2",
                        "c3",
                        "e2",
                    ):
                        self.click(square, command=True)
                elif candidates:
                    self.click(move[:2], command=True)
                    self.click(move[2:], command=True)
                else:
                    self.click(move[:2])
                self.stage = "scores"
            elif self.stage == "scores" and move in self.game.scores:
                assert game.fen() == state()["fen"]
                if candidates:
                    if self.game.running or self.game.pending:
                        return
                    expected = (
                        {"e2e3", "e2e4", "g1f3", "b1c3", "c2c3"}
                        if not self.index
                        else {move}
                    )
                    assert set(self.game.scores) == expected
                    assert self.view._candidate_menu.index("end") + 1 == len(expected)
                if not self.index:
                    assert self.game.scores["e2e3"] < self.game.scores["e2e4"]
                caption(
                    f"{move[:2]} → {move[2:]}   ·   {len(self.game.scores)} legal moves scored"
                )
                self.stage = "send"
                self.until = time.monotonic() + hold
            elif self.stage == "send" and time.monotonic() >= self.until:
                self.click(move[2:])
                if self.view._status.cget("text").startswith("Move unconfirmed"):
                    assert game.fen() == state()["fen"]
                    return
                assert game.move_stack and game.peek().uci() == move, (
                    self.view._status.cget("text")
                )
                truth = state()
                moves_played = truth["moves"]
                if moves_played[-1][0] != move:
                    assert midgame_fast and moves_played[-2][0] == move
                    actual = game.copy()
                    actual.push_uci(moves_played[-1][0])
                    assert actual.fen() == truth["fen"]
                    moves_played = moves_played[:-1]
                else:
                    assert game.fen() == truth["fen"]
                ended = self.last_verified_at
                row = {
                    "move": move,
                    "candidates": self.game.last_score[0],
                    "score_ms": self.game.last_score[1],
                }
                if len(moves_played) >= 3:
                    row.update(
                        event_to_verified_ms=1000 * (ended - moves_played[-2][1]),
                        event_to_applied_ms=1000
                        * (moves_played[-1][1] - moves_played[-2][1]),
                        seen_to_verified_ms=1000 * self.last_reply,
                    )
                if len(self.frames) > 1:
                    row["ui_fps"] = (len(self.frames) - 1) / (
                        self.frames[-1][0] - self.frames[0][0]
                    )
                measurements.append(row)
                print(json.dumps(row), flush=True)
                self.stage = "reply"
                self.deadline = time.monotonic() + 25

    def choose(root, windows):
        return next(w for w in windows if w[2] == sim.pid and TITLE in w[0]), True, True

    def corners(parent):
        time.sleep(0.5)  # allow the newly tiled windows to repaint before calibration
        return tuple(state()["box"])

    def confirm(frame, white, parent, position):
        assert position == position_map(chess.Board(state()["fen"]))
        return True

    try:
        for _ in range(100):
            if (directory / "state.json").exists():
                break
            time.sleep(0.05)
        caption("FENshot reads all 64 squares in one Metal batch.")
        with (
            patch.object(app, "choose_target", choose),
            patch.object(app, "ScoreSession", Driven),
            patch.object(
                app.simpledialog, "askstring", lambda *args, **kw: state()["fen"]
            ),
            patch.object(dialogs, "select_box", corners),
            patch.object(dialogs, "confirm_box", confirm),
        ):
            app.main()
        if errors:
            raise errors[0]
        assert len(measurements) == (3 if midgame_fast else 5)
        (directory / "timings.json").write_text(json.dumps(measurements, indent=2))
    finally:
        sim.terminate()
        sim.wait(timeout=5)
        (directory / "stop").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--theme", choices=("alpha", "wikipedia"), default="alpha")
    parser.add_argument("--hold", type=float, default=0)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--midgame-fast", action="store_true")
    parser.add_argument(
        "--candidates", action="store_true", help="Exercise Command-click scoring"
    )
    opts = parser.parse_args()
    if opts.output:
        opts.output.mkdir(parents=True, exist_ok=False)
        run(opts.output, opts.theme, opts.hold, opts.midgame_fast, opts.candidates)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), opts.theme, opts.hold, opts.midgame_fast, opts.candidates)
