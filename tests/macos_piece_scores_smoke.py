"""Opt-in desktop test. Run with venv/bin/python -m tests.macos_piece_scores_smoke."""

import plistlib
import subprocess
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

import ApplicationServices as AX
import chess
import pyautogui

from chesscheat import piece_scores_app as app
from chesscheat.gui import dialogs
from chesscheat.gui.mac_windows import AppKit, attribute, geometry


def children(widget):
    """Walk Tk descendants to find the visible controls exercised by the test."""
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def click_widget(widget):
    """Click a mapped widget using the real mouse in desktop coordinates."""
    AppKit.NSRunningApplication.currentApplication().activateWithOptions_(
        AppKit.NSApplicationActivateIgnoringOtherApps
    )
    point = (
        widget.winfo_rootx() + widget.winfo_width() / 2,
        widget.winfo_rooty() + widget.winfo_height() / 2,
    )
    pyautogui.click(*point)


def get_button(root, label):
    return next(
        w
        for w in children(root)
        if isinstance(w, (tk.Button, tk.Checkbutton))
        and w.cget("text") == label
        and w.winfo_ismapped()
    )


def square_nodes(window):
    """Read square names and occupied pieces from the native Chess board."""
    for element in attribute(window, "AXChildren") or ():
        squares = attribute(element, "AXChildren") or ()
        if len(squares) == 64:
            return {attribute(n, "AXTitle").split(", ")[-1]: n for n in squares}
    raise RuntimeError("macOS Chess has not exposed its board.")


def board_bounds(session):
    """Locate a straight-on test board and hit-test the 64 resulting centers."""
    nodes = square_nodes(session.target)

    def center_x(name):
        x, _, width, _ = geometry(nodes[name])
        return x + width / 2

    a, h = center_x("a1"), center_x("h1")
    cell = (h - a) / 7
    _, y, _, height = geometry(session.target)
    native = AX.AXUIElementCreateApplication(session.pid)

    def hit(x, y):
        _, node = AX.AXUIElementCopyElementAtPosition(native, x, y, None)
        return (attribute(node, "AXTitle") or "").split(", ")[-1] if node else ""

    ranks = {f"a{i}" for i in range(1, 9)}
    ys = [v for v in range(y, y + height, 2) if hit(a, v) in ranks]
    assert cell > 0 and ys, "Test game must face White with a top-down board."
    box = tuple(round(v) for v in (a - cell / 2, min(ys), h + cell / 2, max(ys) + 2))
    for row in range(8):
        for col in range(8):
            x = box[0] + (col + 0.5) * (box[2] - box[0]) / 8
            y = box[1] + (row + 0.5) * (box[3] - box[1]) / 8
            assert hit(x, y) == chess.square_name(chess.square(col, 7 - row))
    return box


def run(directory):
    """Drive setup, a deliberately lower-scoring choice, and recalibration."""
    document = directory / f"{directory.name}.game"
    document.write_bytes(
        plistlib.dumps(
            {
                "Variant": "normal",
                "WhiteType": "human",
                "BlackType": "program",
                "Position": chess.STARTING_FEN,
                "Holding": "[]",
                "Moves": "",
                "MBCBoardAngle": 89,
                "MBCBoardSpin": 180,
                "MBCSearchTime": 1,
                "MBCSpeakMoves": False,
            }
        )
    )
    subprocess.run(["open", "-a", "Chess", str(document)], check=True)
    time.sleep(1.5)
    choose_window, select_box, confirm_box = (
        app.choose_target,
        dialogs.select_box,
        dialogs.confirm_box,
    )
    result = []
    active = []
    failures = []

    def choose(root, windows):
        index = next(
            i
            for i, (label, _, _) in enumerate(windows)
            if label.startswith("Chess — ") and document.stem in label
        )

        def pick():
            AppKit.NSRunningApplication.currentApplication().activateWithOptions_(
                AppKit.NSApplicationActivateIgnoringOtherApps
            )
            choices = next(w for w in children(root) if isinstance(w, tk.Listbox))
            get_button(root, "Read pieces with FENshot (GPU)").invoke()
            choices.see(index)
            _, y, _, height = choices.bbox(index)
            pyautogui.click(
                choices.winfo_rootx() + 20, choices.winfo_rooty() + y + height / 2
            )
            root.after(200, lambda: click_widget(get_button(root, "Arrange windows")))

        root.after(450, pick)
        return choose_window(root, windows)

    def corners(parent):
        left, top, right, bottom = board_bounds(active[0])
        parent.after(350, lambda: pyautogui.click(left, top))
        parent.after(750, lambda: pyautogui.click(right, bottom))
        return select_box(parent=parent)

    def confirm(*args, parent, **kwargs):
        parent.after(650, lambda: click_widget(get_button(parent, "Looks good")))
        return confirm_box(*args, parent=parent, **kwargs)

    class TestSession(app.ScoreSession):
        def __init__(self, *args):
            super().__init__(*args)
            active.append(self)
            self.phase = "start"
            self.expires = time.monotonic() + 65
            self.root.after(350, self.tick)

        def tick(self):
            try:
                status = self.view._status.cget("text")
                if status.startswith(("Model error", "Forwarding paused")):
                    raise RuntimeError(status)
                if time.monotonic() > self.expires:
                    raise TimeoutError(
                        f"{self.phase}: {self.view._status.cget('text')}"
                    )
                if self.phase == "start" and self.game.ready:
                    assert self.native_chess and self.view.watch.get()
                    pyautogui.click(*self.view.square_position("e2"))
                    self.phase = "scores"
                elif self.phase == "scores" and self.game.scores:
                    assert set(self.game.scores) == {"e2e3", "e2e4"}
                    assert attribute(
                        square_nodes(self.target)["e2"], "AXTitle"
                    ).startswith("white pawn")
                    assert self.game.scores["e2e3"] < self.game.scores["e2e4"]
                    pyautogui.click(*self.view.square_position("e3"))
                    self.phase = "receipt"
                elif self.phase == "receipt" and self.view._status.cget(
                    "text"
                ).startswith("Move unconfirmed"):
                    click_widget(self.view._status)
                    pyautogui.click(*self.view.square_position("e3"))
                elif self.phase == "receipt" and len(self.game.game.move_stack) == 2:
                    nodes = square_nodes(self.target)
                    if attribute(nodes["e3"], "AXTitle") == "white pawn, e3":
                        assert self.game.game.move_stack[0].uci() == "e2e3"
                        assert (
                            self.mac.chess_placement(self.target)
                            == self.game.game.board_fen()
                        )
                        x, y, _, _ = geometry(self.target)
                        AX.AXUIElementSetAttributeValue(
                            self.target,
                            "AXPosition",
                            AX.AXValueCreate(1, (x + 12, y + 8)),
                        )
                        self.phase = "move paused"
                elif self.phase == "move paused" and not self.game.ready:
                    self.phase = "recalibrated"
                    click_widget(get_button(self.root, "Arrange windows"))
                elif self.phase == "recalibrated" and self.game.ready:
                    assert self.frame == geometry(self.target)
                    result.append(
                        "Passed window selection, 64-square calibration, e2e3 delivery, native opponent reply and recalibration."
                    )
                    self.close()
                    return
            except Exception as exc:  # noqa: BLE001 - propagate Tk callback failures to the test process
                failures.append(exc)
                self.close()
                return
            self.root.after(250, self.tick)

    def confirm_receipt(title, message, **kwargs):
        assert title == "Check the move", message
        return (
            attribute(square_nodes(active[0].target)["e3"], "AXTitle")
            == "white pawn, e3"
        )

    with (
        patch.object(app.messagebox, "askyesno", confirm_receipt),
        patch.object(app, "ScoreSession", TestSession),
        patch.object(app, "choose_target", choose),
        patch.object(dialogs, "select_box", corners),
        patch.object(dialogs, "confirm_box", confirm),
    ):
        try:
            app.main()
        finally:
            if active:
                close = attribute(active[0].target, "AXCloseButton")
                if close:
                    AX.AXUIElementPerformAction(close, "AXPress")
    if failures:
        raise failures[0]
    if not result:
        raise RuntimeError("Test ended before verifying the move.")
    print(result[0])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="piece-scores-") as name:
        run(Path(name).resolve())
