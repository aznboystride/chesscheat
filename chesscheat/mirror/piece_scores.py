"""Manual mirror play with local, selected-piece evaluations."""

import time

import chess

from chesscheat.mirror.mirror_game import position_map


class PieceScoreGame:
    """Keep legal history, current selection and asynchronous score results."""

    def __init__(self, playing_white, score, worker, send, render, promote):
        self.game = chess.Board()
        self.playing_white = playing_white
        self.score, self.worker = score, worker
        self.send, self.render, self.promote = send, render, promote
        self.selected = None
        self.scores = {}
        self.revision = 0
        self.last_score = None
        self.busy = False
        self.pending = None
        self.choosing_promotion = False
        self.ready = False

    @property
    def opponent_to_move(self):
        """Whether the watcher can accept a reply from the offline app."""
        return (
            self.ready
            and not self.game.is_game_over()
            and self.game.turn != self.playing_white
        )

    def board_map(self):
        """Return the canonical board map for the mirror and watcher."""
        return position_map(self.game)

    def moves_from(self, square):
        """List legal UCI moves for a single origin in this position."""
        origin = chess.parse_square(square)
        return [
            m.uci()
            for m in self.game.generate_legal_moves(from_mask=chess.BB_SQUARES[origin])
        ]

    def is_legal(self, origin, destination):
        """Check whether a legal move connects the two squares."""
        return any(m[2:4] == destination for m in self.moves_from(origin))

    def clear(self):
        """Invalidate score results, including work already running."""
        self.revision += 1
        self.pending = self.selected = None
        self.scores = {}

    def status(self):
        """Describe the next interaction, or the final outcome."""
        if self.game.is_game_over():
            return f"Game over   {self.game.result()}"
        if self.opponent_to_move:
            return "Opponent’s turn · watch the app or enter their move here."
        return "Your turn · select a piece to see its legal move scores."

    def click(self, square):
        """Select a source or play the specifically clicked legal destination."""
        if not self.ready or self.choosing_promotion or self.game.is_game_over():
            return
        piece = self.game.piece_at(chess.parse_square(square))
        if square == self.selected:
            self.clear()
            self.render(self.status())
        elif piece and piece.color == self.game.turn:
            self.clear()
            moves = self.moves_from(square)
            self.selected = square
            if not moves:
                self.render(f"{square} has no legal moves.")
            elif self.opponent_to_move:
                self.render("Select the opponent’s destination.")
            else:
                self.render(f"Scoring {square}…")
                self.pending = (self.revision, self.game.fen(), moves)
                self._launch()
        elif self.selected and self.is_legal(self.selected, square):
            self.submit_move(self.selected, square)

    def _launch(self):
        if self.busy or self.pending is None:
            return
        revision, fen, moves = self.pending
        self.pending, self.busy = None, True

        def work():
            started = time.monotonic()
            result = self.score(fen, moves)
            return result, 1000 * (time.monotonic() - started)

        def done(result, error):
            self.busy = False
            if revision == self.revision and self.ready:
                if error:
                    self.render(f"Model error · {error}")
                else:
                    self.scores, elapsed = result
                    self.last_score = (len(moves), elapsed)
                    self.render(
                        "Choose any scored square · green marks the best for this piece."
                    )
            self._launch()

        self.worker(work, done)

    def sync_opponent(self, placement):
        """Record the legal reply matching an independently read piece placement."""
        if not self.opponent_to_move or self.choosing_promotion or not placement:
            return
        if self.game.board_fen() == placement:
            return
        board = self.game.copy(stack=False)
        for move in list(board.legal_moves):
            board.push(move)
            if board.board_fen() == placement:
                self.clear()
                self.game.push(move)
                self.render(self.status())
                return True
            board.pop()

    def submit_move(self, origin, destination):
        """Forward our chosen move once, or record an opponent move locally."""
        if not self.ready or self.choosing_promotion:
            return
        moves = [m for m in self.moves_from(origin) if m[2:4] == destination]
        own = not self.opponent_to_move
        if not moves or (
            own
            and (self.selected != origin or not all(m in self.scores for m in moves))
        ):
            return
        revision = self.revision
        chosen = moves[0]
        if len(moves) > 1:
            self.choosing_promotion = True
            try:
                chosen = self.promote(moves, self.scores)
            finally:
                self.choosing_promotion = False
        if chosen not in moves or not self.ready or revision != self.revision:
            return
        if own:
            try:
                if self.send(chosen) is False:
                    self.render(
                        "Move unconfirmed · choose the destination to try again."
                    )
                    return
            except Exception as exc:  # noqa: BLE001 - platform input errors must pause the GUI
                self.ready = False
                self.clear()
                self.render(f"Forwarding paused · {exc}")
                return
        self.clear()
        self.game.push_uci(chosen)
        self.render(self.status())
