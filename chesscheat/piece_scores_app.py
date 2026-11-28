"""Local selected-piece scoring for a manually chosen offline chess window."""

import sys
import tkinter as tk
from tkinter import messagebox


def choose_target(root, windows):
    """Ask which local game window and player side to mirror."""
    dialog = tk.Toplevel(root)
    dialog.title("Choose offline chess window")
    tk.Label(dialog, text="Select the open offline chess game", padx=12, pady=10).pack()
    choices = tk.Listbox(
        dialog, exportselection=False, width=62, height=min(8, len(windows))
    )
    choices.pack(padx=12)
    for label, _, _ in windows:
        choices.insert("end", label)
    choices.selection_set(0)
    side = tk.BooleanVar(dialog, True)
    row = tk.Frame(dialog)
    row.pack()
    for name, val in (("White", True), ("Black", False)):
        tk.Radiobutton(row, text=name, variable=side, value=val).pack(side="left")
    answer = []

    def submit():
        if choices.curselection():
            answer.append((windows[choices.curselection()[0]], side.get()))
            dialog.destroy()

    tk.Button(dialog, text="Arrange windows", command=submit).pack(pady=8)
    dialog.tk.call("tk::PlaceWindow", dialog._w, "center")
    dialog.lift()
    dialog.focus_force()
    root.wait_window(dialog)
    return answer[0] if answer else None


class ScoreSession:
    """Connect window arrangement, board calibration, scoring and mouse input."""

    def __init__(self, root, target, white, scorer):
        from chesscheat.assist import PyAutoGuiActuator
        from chesscheat.gui import mac_windows as mac
        from chesscheat.gui.score_board import ScoreBoard
        from chesscheat.mirror.piece_scores import PieceScoreGame

        self.root, self.mac, self.target, self.pid = root, mac, target[1], target[2]
        self.white, self.frame, self.box, self.watcher = white, None, None, None
        self.calibrating = False
        target_app = (
            mac.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(
                self.pid
            )
        )
        self.native_chess = target_app.bundleIdentifier() == "com.apple.Chess"
        self.actuator = PyAutoGuiActuator(duration=0.35)
        _, _, width, height = mac.usable_screen(mac.geometry(self.target))
        cell = min(64, max(42, min((width // 2 - 24) // 8, (height - 130) // 8)))
        self.view = ScoreBoard(
            root,
            white,
            cell,
            lambda name: name and self.game.click(name),
            self.calibrate,
            self.watch,
        )
        self.game = PieceScoreGame(
            white,
            scorer.score,
            self.view.run_in_background,
            self.send,
            self.render,
            self.view.promotion,
        )
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(300, self.monitor)

    def render(self, status):
        """Draw the current position, scores, and last move on the mirror."""
        self.view._selected = self.game.selected
        self.view.scores = self.game.scores
        last = self.game.game.peek().uci() if self.game.game.move_stack else None
        self.view.update(self.game.board_map(), last, status)

    def watch(self, enabled):
        """Enable or pause screen-based opponent move detection."""
        if self.watcher:
            self.watcher.set_enabled(enabled)

    def pause(self, reason):
        """Invalidate stale work and suspend both input and capture."""
        self.game.ready = False
        self.game.clear()
        if self.watcher:
            self.watcher.stop()
            self.watcher = None
        self.render(reason)

    def monitor(self):
        """Pause if the target changes its frame between user interactions."""
        if self.game.ready:
            try:
                changed = self.mac.geometry(self.target) != self.frame
            except RuntimeError:
                changed = True
            if changed:
                self.pause(
                    "Window moved or closed · arrange and confirm the board again."
                )
            elif (
                self.native_chess
                and self.view.watch.get()
                and self.game.opponent_to_move
            ):
                self.game.sync_opponent(self.mac.chess_placement(self.target))
        self.root.after(300, self.monitor)

    def calibrate(self):
        """Arrange the two windows before accepting the board corners."""
        from chesscheat.gui import dialogs
        from chesscheat.mirror import OpponentWatcher
        from chesscheat.providers import ScreenFrameSource

        if self.calibrating:
            return
        self.calibrating = True
        self.pause("Arrange the windows, then select the board corners.")
        self.root.update_idletasks()
        try:
            size = self.mac.titled_size(
                self.root.winfo_reqwidth(), self.root.winfo_reqheight()
            )
            x, y = self.mac.arrange(self.target, size)
            self.root.geometry(f"+{x}+{y}")
            self.root.deiconify()
            self.root.update()
            self.frame = self.mac.geometry(self.target)
            left, top, width, height = self.frame
            while True:
                box = dialogs.select_box(parent=self.root)
                x1, y1, x2, y2 = box
                if not (
                    left <= x1 < x2 <= left + width
                    and top <= y1 < y2 <= top + height
                    and min(x2 - x1, y2 - y1) >= 80
                ):
                    messagebox.showinfo(
                        "Board bounds",
                        "Select the eight ranks and files inside the chosen window.",
                        parent=self.root,
                    )
                    continue
                source = ScreenFrameSource(box)
                if dialogs.confirm_box(
                    source.grab(),
                    self.white,
                    parent=self.root,
                    position=self.game.board_map(),
                ):
                    break
            self.box = box
            self.game.ready = True
            if not self.native_chess:
                self.watcher = OpponentWatcher(
                    self.game,
                    source.grab,
                    self.view.schedule,
                    enabled=self.view.watch.get(),
                )
                self.watcher.start()
            self.render(self.game.status())
        except (RuntimeError, SystemExit) as exc:
            self.root.deiconify()
            self.pause(f"{exc} · choose Arrange windows to retry.")

        finally:
            self.calibrating = False

    def send(self, uci):
        """Drag one user-selected move and check the visible origin for a change."""
        import time

        from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication

        from chesscheat.assist.pyautogui_actuator import move_pixels

        if self.mac.geometry(self.target) != self.frame:
            raise RuntimeError("Window moved. Arrange windows to recalibrate.")
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(self.pid)
        app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
        self.mac.AX.AXUIElementPerformAction(self.target, "AXRaise")
        time.sleep(0.08)
        points = move_pixels(uci, self.box, self.white)
        if not all(self.mac.target_at(self.target, pt) for pt in points):
            raise RuntimeError(
                "The selected board is covered. Expose it and recalibrate."
            )
        from chesscheat.capture.screenshot import screenshot
        from chesscheat.mirror.move_receipt import origin_changed, origin_patch

        observed = self.mac.chess_placement(self.target) if self.native_chess else None
        if observed and observed != self.game.game.board_fen():
            raise RuntimeError(
                "The boards differ. Synchronize the position before moving."
            )
        patch = origin_patch(points[0], self.box)
        before = None if observed else screenshot(*patch)
        self.actuator.drag(uci, self.box, self.white)
        if len(uci) == 5 and not messagebox.askokcancel(
            "Confirm promotion",
            f"Choose {uci[4].upper()} in the offline app, then confirm the piece matches.",
            parent=self.root,
        ):
            raise RuntimeError(
                "Promotion unconfirmed. Restore the app position before continuing."
            )

        if observed:
            expected = self.game.game.copy(stack=False)
            expected.push_uci(uci)
            accepted = {expected.board_fen()}
            for reply in list(expected.legal_moves):
                expected.push(reply)
                accepted.add(expected.board_fen())
                expected.pop()
            after = None
            for _ in range(12):
                after = self.mac.chess_placement(self.target)
                if after in accepted:
                    return True
                time.sleep(0.1)
            if after == observed:
                return False
            raise RuntimeError("Could not verify the move on the native Chess board.")

        for _ in range(8):
            time.sleep(0.1)
            if origin_changed(before, screenshot(*patch)):
                return True
        return messagebox.askyesno(
            "Check the move",
            f"Did {uci} land in the chess app? Choose Yes to record it or No to try again.",
            parent=self.root,
        )

    def close(self):
        """Stop capture and dismiss the mirror."""
        if self.watcher:
            self.watcher.stop()
        self.game.clear()
        self.root.destroy()


def main():
    """Start scoring for an already-open game from its standard initial position."""
    if sys.platform != "darwin":
        raise SystemExit("Piece scoring currently requires an Apple silicon Mac.")
    from chesscheat.assist.searchless import SearchlessScorer

    try:
        from chesscheat.gui import mac_windows

        scorer = SearchlessScorer()
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(
            f"Local model unavailable: {exc}\nRun the piece-scores setup in README.md."
        ) from exc
    root = tk.Tk()
    root.withdraw()
    windows = mac_windows.visible_windows()
    if not windows:
        raise SystemExit("Open an offline chess game in a visible window first.")
    result = choose_target(root, windows)
    if result is None:
        root.destroy()
        return
    target, white = result
    session = ScoreSession(root, target, white, scorer)
    root.after_idle(session.calibrate)
    root.mainloop()
