"""Tests for macOS layout, blocked input, score ties and drag receipts."""

import importlib.util
import unittest
from unittest.mock import MagicMock, patch


@unittest.skipUnless(importlib.util.find_spec("tkinter"), "requires Tk")
class ScoreOverlayTests(unittest.TestCase):
    def test_exact_ties_share_highlight_in_both_orientations(self):
        from chesscheat.gui.score_board import ScoreBoard

        for white in (True, False):
            view = ScoreBoard.__new__(ScoreBoard)
            view._canvas = MagicMock()
            view._cell = 64
            view._last_move = view._selected = None
            view._board_map = {}
            view.shortlist = False
            view.bottom_white = white
            view.scores = {"b1a3": 0.55, "b1c3": 0.55, "b1d2": 0.549}
            view._draw()
            outlines = [
                call.args
                for call in view._canvas.create_rectangle.call_args_list
                if call.kwargs.get("width") == 4
            ]
            self.assertEqual(len(outlines), 2)
            expected_a3 = (2, 322) if white else (450, 130)
            self.assertIn(expected_a3, [coords[:2] for coords in outlines])

    def test_shared_destination_keeps_both_origins_and_menu_only_refocuses(self):
        from chesscheat.gui.score_board import ScoreBoard

        view = ScoreBoard.__new__(ScoreBoard)
        view._canvas, view._candidates, view._candidate_menu = (
            MagicMock(),
            MagicMock(),
            MagicMock(),
        )
        view._click = MagicMock()
        view._board_map, view.scores = {}, {}
        view._last_move, view._selected = None, "c2"
        view._cell, view.bottom_white, view.shortlist = 64, True, False
        view.set_scores({"b1c3": 0.56, "c2c3": 0.52}, True)
        view._draw()
        labels = [c.kwargs["text"] for c in view._canvas.create_text.call_args_list]
        self.assertIn("c2 0.52", labels)
        self.assertIn("b1 0.56", labels)
        entries = view._candidate_menu.add_command.call_args_list
        self.assertEqual(len(entries), 2)
        self.assertIn("b1 → c3", entries[0].kwargs["label"])
        entries[0].kwargs["command"]()
        view._click.assert_called_once_with("b1", True)


@unittest.skipUnless(
    importlib.util.find_spec("ApplicationServices"), "requires macOS AX"
)
class PlacementTests(unittest.TestCase):
    def test_edges_and_center_leave_room_for_entire_mirror(self):
        from chesscheat.gui.mac_windows import free_position

        screen = (0, 31, 1440, 808)
        for frame in [(0, 32, 700, 680), (720, 40, 700, 680), (650, 300, 170, 235)]:
            pos = free_position(frame, screen, (480, 600))
            self.assertIsNotNone(pos)
            x, y = pos
            fx, fy, w, h = frame
            self.assertTrue(
                x + 480 <= fx or x >= fx + w or y + 600 <= fy or y >= fy + h
            )
        self.assertIsNone(free_position((0, 31, 1440, 808), screen, (480, 600)))

    def test_fullscreen_fallback_avoids_the_origin(self):
        from chesscheat.gui import mac_windows as mac

        with (
            patch.object(mac, "geometry", return_value=(0, 0, 1440, 900)),
            patch.object(mac, "usable_screen", return_value=(0, 31, 1440, 808)),
            patch.object(mac, "attribute", return_value=True),
            self.assertRaisesRegex(RuntimeError, "Exit full screen"),
        ):
            mac.arrange(object(), (516, 615))


@unittest.skipUnless(importlib.util.find_spec("numpy"), "requires numpy")
class ReceiptTests(unittest.TestCase):
    def test_highlight_alone_keeps_move_unconfirmed(self):
        import numpy as np

        from chesscheat.mirror.move_receipt import origin_changed

        before = np.full((50, 50, 4), 30, dtype=np.uint8)
        self.assertFalse(origin_changed(before, before + 25))
        before[10:35, 12:38, :3] = 155
        self.assertTrue(origin_changed(before, np.full_like(before, 40)))
