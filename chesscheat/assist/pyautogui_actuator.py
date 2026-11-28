"""The ``PyAutoGuiActuator`` move actuator and its pixel-geometry helper."""

from chesscheat import board
from chesscheat.interfaces import MoveActuator


def move_pixels(uci, box, playing_white):
    """Map a UCI move to its origin and destination pixel centres.

    Pure geometry: locates the centre of the move's from- and to-squares in
    absolute screen coordinates, given the board's bounding box and
    orientation.

    Args:
        uci: A move in UCI notation; only the first four characters (the
            origin and destination squares) are used.
        box: The board's ``(x1, y1, x2, y2)`` bounding box in absolute
            screen coordinates.
        playing_white: True if the board is oriented from white's
            perspective.

    Returns:
        A ``((from_x, from_y), (to_x, to_y))`` pair of float pixel centres.
    """
    x1, y1, x2, y2 = box
    cell_w, cell_h = (x2 - x1) / 8, (y2 - y1) / 8

    def centre(name):
        row, col = board.cell_of(*board.parse_square(name), playing_white)
        return x1 + (col + 0.5) * cell_w, y1 + (row + 0.5) * cell_h

    return centre(uci[0:2]), centre(uci[2:4])


class PyAutoGuiActuator(MoveActuator):
    """Plays a move by dragging the mouse with ``pyautogui``.

    First **clicks the piece** on its origin square to bring the chess app's
    window to the front -- on macOS the first click on an inactive window
    only activates it and is otherwise swallowed, so a drag started cold
    could be lost -- pauses briefly, then drags: presses the left button on
    the same square, moves to the destination and releases. The piece thus
    receives two presses (focus click, then the drag's mouse-down), the
    click-drag gesture most web boards expect. A promotion suffix in the
    move is ignored; the site's own promotion prompt (if any) is not
    handled.

    Built for speed: ``pyautogui``'s global after-every-call pause (0.1 s by
    default, five calls per move) is switched off, the focus pause is a few
    hundredths of a second and the drag itself takes ``duration`` --
    ``pyautogui`` only animates a move *longer* than 0.1 s (shorter ones
    jump straight to the destination) and a web board needs those
    intermediate motion events to register a drag, so the default sits
    just above that floor.

    Attributes:
        duration: Seconds the cursor takes to travel between squares.
        focus_pause: Seconds to wait after the focusing click before the
            drag begins, giving the window time to come to the front.
    """

    def __init__(self, duration=0.15, focus_pause=0.05):
        """Initialise the actuator.

        Args:
            duration: Seconds the drag from origin to destination takes.
                Keep it above 0.1: at or below that ``pyautogui`` jumps
                instead of moving, which web boards may not see as a drag.
            focus_pause: Seconds between the focusing click on the piece
                and the start of the drag.
        """
        self.duration = duration
        self.focus_pause = focus_pause

    @staticmethod
    def _pyautogui():
        """Import ``pyautogui`` with its per-call pause disabled."""
        import pyautogui

        pyautogui.PAUSE = 0
        return pyautogui

    def apply(self, uci, box, playing_white):
        """Click the piece to focus the app, then drag it to play ``uci``.

        Args:
            uci: The move in UCI notation.
            box: The board's ``(x1, y1, x2, y2)`` screen bounding box.
            playing_white: True if the board is from white's perspective.
        """
        import time

        pyautogui = self._pyautogui()
        (from_x, from_y), (to_x, to_y) = move_pixels(uci, box, playing_white)
        pyautogui.moveTo(from_x, from_y)
        pyautogui.click()                     # activate the chess app window
        time.sleep(self.focus_pause)
        pyautogui.mouseDown(button="left")    # second press: start the drag
        pyautogui.moveTo(to_x, to_y, duration=self.duration)
        pyautogui.mouseUp(button="left")

    def drag(self, uci, box, playing_white):
        """Send a native left-drag to a window the caller already activated."""
        cursor = self._pyautogui()
        origin, target = move_pixels(uci, box, playing_white)
        cursor.moveTo(*origin)
        cursor.dragTo(*target, duration=max(self.duration, 0.2), button="left")

    def point_to(self, x, y):
        """Move the pointer to ``(x, y)`` without clicking.

        Args:
            x: Absolute screen x coordinate.
            y: Absolute screen y coordinate.
        """
        self._pyautogui().moveTo(x, y)
