"""Opt-in checkpoint regression tests plus deterministic read confirmation tests."""

import importlib.util
import unittest
from pathlib import Path

try:
    import chess
    import numpy as np
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest("requires python-chess, numpy and Pillow") from exc

from chesscheat.mirror.mirror_game import position_map
from chesscheat.recognition.fenshot import MODEL, Fenshot, StablePlacement
from tests.fixtures.generate_boards import THEMES, load_pieces, render_board


class ConfirmationTests(unittest.TestCase):
    def test_requires_two_identical_confident_samples(self):
        stable = StablePlacement()
        self.assertIsNone(stable.update("a"))
        self.assertIsNone(stable.update(None))
        self.assertIsNone(stable.update("a"))
        self.assertIsNone(stable.update("b"))
        self.assertEqual(stable.update("b"), "b")


@unittest.skipUnless(
    MODEL.exists() and importlib.util.find_spec("mlx"),
    "local FENshot GPU checkpoint required",
)
class ClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = Fenshot()

    def check_image(self, image, board, white):
        frame = np.asarray(image.convert("RGBA"))[..., [2, 1, 0, 3]].copy()
        self.assertEqual(self.reader.read(frame, white), board.board_fen())

    def test_committed_images_all_64_squares(self):
        for path in sorted((Path(__file__).parent / "fixtures/boards").glob("*/*.png")):
            board = chess.Board()
            for move in ("e4", "c5", "Nf3")[
                : ("start", "e4", "c5", "nf3").index(path.stem)
            ]:
                board.push_san(move)
            with self.subTest(path=path), Image.open(path) as im:
                self.check_image(im, board, True)

    def test_midgame_special_moves_both_orientations(self):
        for fen, move in [
            ("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 20", "e8c8"),
            ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 30", "e5d6"),
            ("8/P7/6k1/8/8/8/8/4K3 w - - 0 41", "a7a8n"),
        ]:
            board = chess.Board(fen)
            for ply in range(2):
                for white in (True, False):
                    mapping = position_map(board)
                    if not white:
                        mapping = {(7 - f, 9 - r): v for (f, r), v in mapping.items()}
                    image = render_board(
                        mapping, load_pieces("wikipedia"), *THEMES["wikipedia"]
                    )
                    self.check_image(image, board, white)
                if not ply:
                    board.push_uci(move)
