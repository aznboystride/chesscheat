"""Score legal (position, move) pairs with DeepMind's local 270M transformer."""

import json
import math
from pathlib import Path

CACHE = Path.home() / "Library/Caches/chesscheat/searchless-270m"
ALPHABET = "0123456789abcdefghpnrkqPBNRQKw."


def encode_board(fen):
    """Encode the 77 board tokens in the original searchless-chess vocabulary."""
    squares, turn, castling, ep, half, full = fen.split()
    layout = "".join(
        "." * int(ch) if ch.isdigit() else ch for ch in squares if ch != "/"
    )
    fields = turn + layout + castling.replace("-", "").ljust(4, ".")
    fields += ep.replace("-", "..") + half.ljust(3, ".") + full.ljust(3, ".")
    if len(fields) != 77:
        raise ValueError("Position exceeds the checkpoint's 77-token format")
    return [ALPHABET.index(ch) for ch in fields]


class SearchlessScorer:
    """MLX inference using the original non-causal attention and gated MLP."""

    def __init__(self, directory=CACHE):
        import mlx.core as mx

        self.mx = mx
        self.w = mx.load(str(directory / "model.safetensors"))
        self.actions = {
            move: i
            for i, move in enumerate(
                json.loads((directory / "actions.json").read_text())
            )
        }
        self.buckets = mx.array(
            json.loads((directory / "bucket_values.json").read_text())
        )
        # Materialize lazy file reads on their owning stream before Tk hands
        # inference to a worker thread.
        mx.eval(*self.w.values(), self.buckets)
        mx.set_cache_limit(64 * 1024 * 1024)

    def score(self, fen, moves):
        """Return mover-relative expected values keyed by candidate UCI move."""
        if not moves:
            return {}
        scores = self._predict(fen, moves, self.w)
        # A decisive position can overflow a half-precision intermediate.
        # Recompute only affected candidates with the original compute precision.
        retry = [move for move, value in scores.items() if not math.isfinite(value)]
        if retry:
            weights = {
                key: weight.astype(self.mx.float32) for key, weight in self.w.items()
            }
            scores.update(self._predict(fen, retry, weights))
            if not all(math.isfinite(value) for value in scores.values()):
                raise ValueError("The model returned an invalid score.")
        return scores

    def _predict(self, fen, moves, w):
        mx = self.mx
        prefix = [0] + encode_board(fen)
        tokens = mx.array([prefix + [self.actions[move]] for move in moves])
        h = w["w0"][tokens] * 32 + w["w1"]

        def norm(x, index):
            return mx.fast.layer_norm(
                x, w[f"w{2 + 2 * index}"], w[f"w{3 + 2 * index}"], 1e-5
            )

        # The exporter groups tensors by operation: norms start at w2,
        # attention projections at w68, and gated MLPs at w132.
        for layer in range(16):
            x = norm(h, 2 * layer)
            a = 68 + 4 * layer
            q, k, v = [
                (x @ w[f"w{j}"]).reshape(len(moves), 79, 8, 128).transpose(0, 2, 1, 3)
                for j in range(a, a + 3)
            ]
            attended = mx.fast.scaled_dot_product_attention(q, k, v, scale=128**-0.5)
            h = (
                h
                + attended.transpose(0, 2, 1, 3).reshape(len(moves), 79, 1024)
                @ w[f"w{a + 3}"]
            )
            x = norm(h, 2 * layer + 1)
            m = 132 + 3 * layer
            gate = x @ w[f"w{m}"]
            h = h + ((gate * mx.sigmoid(gate)) * (x @ w[f"w{m + 1}"])) @ w[f"w{m + 2}"]
        logits = norm(h[:, -1], 32) @ w["w180"] + w["w181"]
        scores = mx.softmax(logits.astype(mx.float32), axis=-1) @ self.buckets
        return dict(zip(moves, scores.tolist()))
