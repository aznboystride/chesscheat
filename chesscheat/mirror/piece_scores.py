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
        self.shortlist = False
        self.running = None
        self.pending = {}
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

    def suspend(self):
        """Cancel outstanding requests while keeping confirmed candidate scores."""
        self.revision += 1
        self.pending.clear()
        if not self.shortlist:
            self.selected = None
            self.scores.clear()

    def clear(self):
        """Invalidate score results, including work already running."""
        self.shortlist = False
        self.suspend()

    def status(self):
        """Describe the next interaction, or the final outcome."""
        if self.game.is_game_over():
            return f"Game over   {self.game.result()}"
        if self.opponent_to_move:
            return "Opponent’s turn · watch the app or enter their move here."
        if self.shortlist:
            return "⌘-click to compare candidates. Plain-click a scored destination for the selected piece to play."
        return "Click a piece to score all its moves, or ⌘-click a piece and its candidate squares."

    def click(self, square, command=False):
        """Select a source or play the specifically clicked legal destination."""
        if not self.ready or self.choosing_promotion or self.game.is_game_over():
            return
        piece = self.game.piece_at(chess.parse_square(square))
        if command:
            if not self.opponent_to_move:
                self._candidate_click(square, piece)
            return
        if self.shortlist and piece and piece.color == self.game.turn:
            self.selected = square
            self.render(self.status())
            return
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
                self._request(moves)
        elif self.selected and self.is_legal(self.selected, square):
            self.submit_move(self.selected, square)

    def _candidate_click(self, square, piece):
        if piece and piece.color == self.playing_white:
            if self.moves_from(square):
                if not self.shortlist:
                    self.clear()
                    self.shortlist = True
                self.selected = square
                self.render(self.status())
            return
        if not self.shortlist or self.selected is None:
            return
        moves = [m for m in self.moves_from(self.selected) if m[2:4] == square]
        if not moves:
            return
        chosen = self._choose_variant(moves)
        if chosen:
            self._request([chosen])

    def _choose_variant(self, moves):
        if len(moves) == 1:
            return moves[0]
        revision = self.revision
        self.choosing_promotion = True
        try:
            chosen = self.promote(moves, self.scores)
        finally:
            self.choosing_promotion = False
        if self.ready and revision == self.revision and chosen in moves:
            return chosen
        return None

    def _request(self, moves):
        active = (
            self.running[1] if self.running and self.running[0] == self.revision else ()
        )
        for move in moves:
            if move not in self.scores and move not in active:
                self.pending[move] = None
        self._launch()

    def _launch(self):
        if self.running or not self.pending:
            return
        moves = list(self.pending)
        self.pending.clear()
        revision, fen = self.revision, self.game.fen()
        self.running = (revision, moves)
        if self.shortlist:
            self.render(f"Scoring {', '.join(moves)}…")

        def work():
            started = time.monotonic()
            result = self.score(fen, moves)
            return result, 1000 * (time.monotonic() - started)

        def done(result, error):
            self.running = None
            if revision == self.revision and self.ready:
                if error:
                    self.render(f"Model error · {error}")
                else:
                    scores, elapsed = result
                    self.scores.update(scores)
                    self.last_score = (len(moves), elapsed)
                    self.render(
                        self.status()
                        if self.shortlist
                        else "Choose any scored square · green marks the best for this piece."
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
        if own:
            if self.selected != origin:
                return
            moves = [m for m in moves if m in self.scores]
        if not moves:
            return
        chosen = self._choose_variant(moves)
        if not chosen:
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
                self.suspend()
                self.render(f"Forwarding paused · {exc}")
                return
        self.clear()
        self.game.push_uci(chosen)
        self.render(self.status())
