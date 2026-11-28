"""Local selected-piece scoring for a manually chosen offline chess window."""

import sys
import time
import tkinter as tk
from collections import deque
from tkinter import messagebox, simpledialog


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
    visual = tk.BooleanVar(dialog, True)
    tk.Checkbutton(
        dialog, text="Read pieces with FENshot (GPU)", variable=visual
    ).pack()
    answer = []

    def submit():
        if choices.curselection():
            answer.append(
                (windows[choices.curselection()[0]], side.get(), visual.get())
            )
            dialog.destroy()

    tk.Button(dialog, text="Arrange windows", command=submit).pack(pady=8)
    dialog.tk.call("tk::PlaceWindow", dialog._w, "center")
    dialog.lift()
    dialog.focus_force()
    root.wait_window(dialog)
    return answer[0] if answer else None


class ScoreSession:
    """Connect window arrangement, board calibration, scoring and mouse input."""

    def __init__(self, root, target, white, scorer, reader=None):
        from chesscheat.assist import PyAutoGuiActuator
        from chesscheat.gui import mac_windows as mac
        from chesscheat.gui.score_board import ScoreBoard
        from chesscheat.mirror.piece_scores import PieceScoreGame

        self.root, self.mac, self.target, self.pid = root, mac, target[1], target[2]
        self.white, self.frame, self.box, self.watcher = white, None, None, None
        from chesscheat.recognition.fenshot import StablePlacement

        self.reader = reader
        self.source = None
        self.frames = deque(maxlen=120)
        self.reply_started = self.last_reply = self.fast_reply = None
        self.first_seen = None
        self.last_verified_at = None
        self.stable = StablePlacement()
        self.unreadable_since = None
        self.scan_warning = False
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
            lambda name, command=False: self.game.click(name, command),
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
        self.update_timings()
        if self.reader:
            self.root.after(20, self.scan)

    def update_timings(self):
        """Refresh display metrics from completed reads and verified turns."""
        now = time.monotonic()
        while self.frames and self.frames[0][0] < now - 1:
            self.frames.popleft()
        frames = self.frames
        if len(frames) > 1:
            fps = (len(frames) - 1) / (frames[-1][0] - frames[0][0])
            read_ms = sum(row[1] for row in frames) / len(frames)
            gpu_ms = sum(row[2] for row in frames) / len(frames)
            scan = f"{fps:.1f} FPS  ·  GPU batch {gpu_ms:.1f} ms  ·  capture + read {read_ms:.1f} ms"
        else:
            scan = "Board scan —"
        score = "Scores —"
        if self.game.last_score is not None:
            count, elapsed = self.game.last_score
            score = f"Scores {elapsed:.0f} ms ({count} moves)"
        last = "—" if self.last_reply is None else f"{self.last_reply:.2f} s"
        live = (
            ""
            if self.reply_started is None
            else f"   ·   Current {now - self.reply_started:.2f} s"
        )
        self.view.timings.set(
            f"{scan}\n{score}\nOpponent seen → verified reply: last {last}{live}"
        )
        self.root.after(250, self.update_timings)

    def read_position(self):
        """Timestamp the captured pixels before classifying their contents."""
        image = self.source.grab()
        self.captured_at = time.monotonic()
        return self.reader.read(image, self.white)

    def verify_reply(self):
        finished = time.monotonic()
        self.last_verified_at = finished
        if self.reply_started is not None:
            self.last_reply = finished - self.reply_started
        self.reply_started = None
        return True

    def scan(self):
        """Sample the current crop without queuing stale frames behind the GPU."""
        started = time.monotonic()
        if self.game.ready and self.view.watch.get() and not self.calibrating:
            try:
                observed = self.read_position()
                self.frames.append(
                    (
                        started,
                        1000 * (time.monotonic() - started),
                        self.reader.last_predict_ms,
                    )
                )
                if observed != self.stable.previous:
                    self.first_seen = self.captured_at
                placement = self.stable.update(observed)
                if placement and self.game.sync_opponent(placement):
                    self.reply_started = self.first_seen or started
                    if self.fast_reply and self.fast_reply[0] == placement:
                        self.reply_started = self.fast_reply[1]
                    self.fast_reply = None
                if placement == self.game.game.board_fen():
                    self.unreadable_since = None
                    if self.scan_warning:
                        self.render(self.game.status())
                    self.scan_warning = False
                else:
                    self.unreadable_since = self.unreadable_since or started
                    if started - self.unreadable_since > 0.6 and not self.scan_warning:
                        self.render(
                            "Board unclear or out of sync · uncover it or choose Arrange windows to rescan."
                        )
                        self.scan_warning = True
            except (OSError, RuntimeError, ValueError) as exc:
                self.pause(f"Capture paused · {exc}")
        self.root.after(
            max(1, round(1000 / 60 - 1000 * (time.monotonic() - started))), self.scan
        )

    def visual_board(self, placement):
        """Preserve tracked history or confirm metadata unavailable from pixels."""
        import chess

        if placement == self.game.game.board_fen():
            return self.game.game
        if placement == chess.STARTING_BOARD_FEN:
            return chess.Board()
        value = f"{placement} w - - 0 1"
        while True:
            value = simpledialog.askstring(
                "Join position",
                "Confirm the FEN: side to move (w/b), castling rights, en passant square, "
                "halfmove clock and move number. If unknown, counters start at 0 and 1. "
                "Repetition history starts here.",
                initialvalue=value,
                parent=self.root,
            )
            if value is None:
                raise RuntimeError("Position setup cancelled")
            try:
                candidate = chess.Board(value)
                if (
                    len(value.split()) == 6
                    and candidate.is_valid()
                    and candidate.board_fen() == placement
                ):
                    return candidate
            except ValueError:
                pass
            messagebox.showinfo(
                "Check FEN",
                "Enter a legal six-field FEN matching the recognized pieces.",
                parent=self.root,
            )

    def render(self, status):
        """Draw the current position, scores, and last move on the mirror."""
        self.view._selected = self.game.selected
        self.view.set_scores(self.game.scores, self.game.shortlist)
        last = self.game.game.peek().uci() if self.game.game.move_stack else None
        self.view.update(self.game.board_map(), last, status)

    def watch(self, enabled):
        """Enable or pause screen-based opponent move detection."""
        self.stable.update(None)
        if self.watcher:
            self.watcher.set_enabled(enabled)

    def pause(self, reason):
        """Invalidate stale work and suspend both input and capture."""
        self.stable.update(None)
        self.frames.clear()
        self.unreadable_since = None
        self.scan_warning = False
        self.reply_started = self.fast_reply = self.first_seen = None
        self.game.ready = False
        self.game.suspend()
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
                not self.reader
                and self.native_chess
                and self.view.watch.get()
                and self.game.opponent_to_move
            ):
                started = time.monotonic()
                if self.game.sync_opponent(self.mac.chess_placement(self.target)):
                    self.reply_started = started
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
                if self.reader:
                    from chesscheat.capture.board_crop import BoardCrop

                    source = BoardCrop(box)
                else:
                    source = ScreenFrameSource(box)
                image = source.grab()
                preview = self.game.board_map()
                if self.reader:
                    import chess

                    from chesscheat.mirror.mirror_game import position_map

                    first = self.reader.read(image, self.white)
                    time.sleep(0.02)
                    image = source.grab()
                    placement = self.reader.read(image, self.white)
                    if not placement or first != placement:
                        raise RuntimeError(
                            "FENshot could not read this board reliably. Try a flat 2D theme and rescan"
                        )
                    preview = position_map(chess.Board(placement + " w - - 0 1"))
                if dialogs.confirm_box(
                    image,
                    self.white,
                    parent=self.root,
                    position=preview,
                ):
                    break
            if self.reader:
                position = self.visual_board(placement)
                if position is not self.game.game:
                    self.game.clear()
                    self.game.game = position
            self.source = source
            self.box = box
            self.game.ready = True
            if not self.reader and not self.native_chess:
                self.watcher = OpponentWatcher(
                    self.game,
                    source.grab,
                    self.view.schedule,
                    enabled=self.view.watch.get(),
                )
                self.watcher.start()
            self.render(self.game.status())
        except (OSError, RuntimeError, ValueError, SystemExit) as exc:
            self.root.deiconify()
            self.pause(f"{exc} · choose Arrange windows to retry.")

        finally:
            self.calibrating = False

    def send(self, uci):
        """Drag one user-selected move and check the visible origin for a change."""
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

        if self.reader:
            observed = self.read_position()
            time.sleep(0.02)
            if not observed or self.read_position() != observed:
                raise RuntimeError(
                    "FENshot could not confirm the board before moving. Rescan."
                )
        else:
            observed = (
                self.mac.chess_placement(self.target) if self.native_chess else None
            )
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
            from chesscheat.recognition.fenshot import StablePlacement

            receipt = StablePlacement()
            first = None
            for _ in range(24):
                if self.reader:
                    raw = self.read_position()
                    if raw != receipt.previous:
                        first = self.captured_at
                    after = receipt.update(raw)
                else:
                    after = self.mac.chess_placement(self.target)
                if after in accepted:
                    if self.reader and after != expected.board_fen():
                        self.fast_reply = (after, first)
                    return self.verify_reply()
                time.sleep(0.05)
            if after == observed:
                return False
            raise RuntimeError("Could not verify the move on the selected chessboard.")

        for _ in range(8):
            time.sleep(0.1)
            if origin_changed(before, screenshot(*patch)):
                return self.verify_reply()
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
    target, white, visual = result
    reader = None
    if visual:
        from chesscheat.recognition.fenshot import Fenshot

        try:
            reader = Fenshot()
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            root.destroy()
            raise SystemExit(
                f"FENshot unavailable: {exc}. Run scripts/install_fenshot.py with the project venv."
            ) from exc
    session = ScoreSession(root, target, white, scorer, reader)
    root.after_idle(session.calibrate)
    root.mainloop()
