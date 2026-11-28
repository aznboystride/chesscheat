"""Regression coverage for the user-directed piece-scoring workflow."""

import importlib.util
import unittest

from chesscheat.app import build_parser
from chesscheat.assist.searchless import encode_board


class EncodingTests(unittest.TestCase):
    def test_cli_mode_is_optional(self):
        self.assertEqual(build_parser().parse_args([]).mode, "reader")
        self.assertEqual(
            build_parser().parse_args(["--mode", "piece-scores"]).mode, "piece-scores"
        )

    def test_board_fields_match_reference_tokens(self):
        fen = "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3"
        tokens = encode_board(fen)
        self.assertEqual(len(tokens), 77)
        self.assertEqual(tokens[0], 29)
        self.assertEqual(tokens[65:71], [28, 27, 21, 22, 15, 6])


@unittest.skipUnless(importlib.util.find_spec("chess"), "requires python-chess")
class PieceScoreTests(unittest.TestCase):
    def setUp(self):
        import chess

        from chesscheat.mirror.piece_scores import PieceScoreGame

        self.chess = chess
        self.jobs = []
        self.sent = []
        self.messages = []
        self.game = PieceScoreGame(
            True,
            lambda _, moves: {m: i / 10 for i, m in enumerate(moves)},
            lambda work, done: self.jobs.append((work, done)),
            self.sent.append,
            self.messages.append,
            lambda moves, _: next(m for m in moves if m.endswith("n")),
        )
        self.game.ready = True

    def finish(self):
        work, done = self.jobs.pop(0)
        done(work(), None)

    def test_selection_does_not_play_and_weaker_choice_is_honored(self):
        self.game.click("g1")
        self.game.click("h3")
        self.assertEqual(self.sent, [])
        self.finish()
        self.assertEqual(set(self.game.scores), {"g1f3", "g1h3"})
        weak = min(self.game.scores, key=self.game.scores.get)
        self.game.click(weak[2:])
        self.game.click(weak[2:])
        self.assertEqual(self.sent, [weak])
        self.assertEqual(self.game.scores, {})
        self.game.submit_move("e7", "e5")
        self.assertEqual(self.sent, [weak])

    def test_reselect_deselect_and_invalidate_pending_jobs(self):
        self.game.click("e2")
        self.game.click("d2")
        self.finish()
        self.assertEqual(self.game.scores, {})
        self.game.click("d2")
        self.finish()
        self.assertIsNone(self.game.selected)
        self.assertEqual(self.game.scores, {})
        self.assertEqual(self.sent, [])

    def test_pinned_piece_cannot_move_sideways(self):
        self.game.game = self.chess.Board("4r1k1/8/8/8/8/8/4R3/4K3 w - - 0 1")
        self.assertNotIn("e2a2", self.game.moves_from("e2"))
        self.assertIn("e2e8", self.game.moves_from("e2"))

    def test_blocked_piece_does_no_model_work(self):
        self.game.click("c1")
        self.assertEqual(self.jobs, [])

    def test_black_castling_en_passant_and_promotion(self):
        self.game.game = self.chess.Board("r3k2r/8/8/8/8/8/8/4K3 b kq - 0 1")
        self.game.playing_white = False
        self.game.click("e8")
        self.finish()
        self.assertIn("e8g8", self.game.scores)
        self.game.click("g8")
        self.assertEqual(self.sent, ["e8g8"])
        self.game.playing_white = True
        self.game.game = self.chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2")
        self.assertIn("e5d6", self.game.moves_from("e5"))
        self.game.game = self.chess.Board("8/P7/6k1/8/8/8/8/4K3 w - - 0 1")
        self.game.click("a7")
        self.finish()
        self.assertEqual(set(self.game.scores), {"a7a8" + s for s in "qrbn"})
        self.game.click("a8")
        self.assertEqual(self.sent[-1], "a7a8n")

    def test_native_reply_requires_an_exact_legal_position_and_never_sends(self):
        self.game.game.push_uci("e2e3")
        self.game.sync_opponent(None)
        self.game.sync_opponent(self.chess.STARTING_BOARD_FEN)
        self.assertEqual(len(self.game.game.move_stack), 1)
        observed = self.game.game.copy()
        observed.push_uci("g7g5")
        self.game.sync_opponent(observed.board_fen())
        self.assertEqual(self.game.game.fen(), observed.fen())
        self.game.sync_opponent(observed.board_fen())
        self.assertEqual(self.sent, [])

    def test_failed_send_preserves_position_and_pauses(self):
        def fail(_):
            raise RuntimeError("window moved")

        self.game.send = fail
        self.game.click("e2")
        self.finish()
        self.game.click("e4")
        self.assertFalse(self.game.ready)
        self.assertFalse(self.game.game.move_stack)

    def test_missed_drag_can_retry_without_reselecting(self):
        self.game.send = lambda _: False
        self.game.click("e2")
        self.finish()
        self.game.click("e3")
        self.assertFalse(self.game.game.move_stack)
        self.assertTrue(self.game.ready)
        self.game.send = self.sent.append
        self.game.click("e3")
        self.assertEqual(self.sent, ["e2e3"])

    def test_recalibration_invalidates_open_promotion(self):
        self.game.game = self.chess.Board("8/P7/6k1/8/8/8/8/4K3 w - - 0 1")

        def promote(moves, _):
            self.game.clear()
            return moves[0]

        self.game.promote = promote
        self.game.click("a7")
        self.finish()
        self.game.click("a8")
        self.assertEqual(self.sent, [])

    def test_position_change_invalidates_scoring(self):
        self.game.click("e2")
        self.game.clear()
        self.game.ready = False
        self.finish()
        self.assertEqual(self.game.scores, {})
