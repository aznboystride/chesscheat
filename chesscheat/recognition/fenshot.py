"""Batched Metal inference with the upstream FENshot v2 tile weights."""

import hashlib
import re
import time
from pathlib import Path

import numpy as np

MODEL = Path.home() / "Library/Caches/chesscheat/fenshot/chess-tiles-v2.onnx"
REVISION = "c7c2255e26ddeab5dcc785916ebdb27b33ee6aed"
SHA256 = "883f6a8e639e6d6b6399b3fda0508ad772e3c6f9cefa2e678a13f27b9fa6248d"
LABELS = "1KQRBNPkqrbnp"


class Fenshot:
    """Read the calibrated BGRA board crop in one batch of 64 squares."""

    def __init__(self, path=MODEL):
        import mlx.core as mx
        import onnx
        from mlx import nn
        from onnx import numpy_helper

        if not mx.metal.is_available():
            raise RuntimeError("FENshot requires an available Metal GPU.")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("FENshot checkpoint checksum mismatch.")
        with mx.stream(mx.gpu):
            weights = {
                v.name: mx.array(numpy_helper.to_array(v)).astype(mx.float16)
                for v in onnx.load_from_string(data).graph.initializer
                if v.name.startswith("net.")
            }
            conv = [
                (
                    weights[f"net.conv{i}.weight"].transpose(0, 2, 3, 1),
                    weights[f"net.conv{i}.bias"],
                )
                for i in (1, 2, 3)
            ]
            fc = [
                (weights[f"net.fc{i}.weight"].T, weights[f"net.fc{i}.bias"])
                for i in (1, 2)
            ]
            pool = nn.MaxPool2d(2, 2)
            mx.eval(conv, fc)

        def logits(tiles):
            x = tiles.reshape(-1, 32, 32, 1).astype(mx.float16)
            for kernel, bias in conv:
                x = pool(mx.maximum(mx.conv2d(x, kernel, padding=1) + bias, 0))
            # The ONNX head flattens NCHW, while Metal convolutions use NHWC.
            x = x.transpose(0, 3, 1, 2).reshape(-1, 1024)
            x = mx.maximum(x @ fc[0][0] + fc[0][1], 0)
            return mx.softmax((x @ fc[1][0] + fc[1][1]).astype(mx.float32), axis=-1)

        def preprocess(frame):
            height, width, _ = frame.shape

            # Upstream half-pixel bilinear resize, including clamped edge samples.
            def axis(length):
                v = mx.clip(
                    (mx.arange(256) + 0.5) * (length / 256) - 0.5, 0, length - 1
                )
                lo = v.astype(mx.int32)
                return lo, mx.minimum(lo + 1, length - 1), v - lo

            x, xx, u = axis(width)
            y, yy, v = axis(height)
            gray = frame[..., :3].astype(mx.float32) @ mx.array([0.114, 0.587, 0.299])
            top = gray[y[:, None], x] * (1 - u) + gray[y[:, None], xx] * u
            bottom = gray[yy[:, None], x] * (1 - u) + gray[yy[:, None], xx] * u
            board = (top * (1 - v[:, None]) + bottom * v[:, None]) / 255
            return (
                board.reshape(8, 32, 8, 32)[::-1]
                .transpose(0, 2, 1, 3)
                .reshape(64, 1024)
            )

        self.last_predict_ms = None
        self.mx = mx
        self.tiles = mx.compile(preprocess)
        self.predict = mx.compile(logits)

    def read(self, frame, white_bottom):
        with self.mx.stream(self.mx.gpu):
            tiles = self.tiles(self.mx.array(frame))
            self.mx.eval(tiles)
            start = time.monotonic()
            probs = np.asarray(self.predict(tiles))  # blocks until Metal completes
            self.last_predict_ms = 1000 * (time.monotonic() - start)
        if not np.isfinite(probs).all() or probs.max(axis=1).min() < 0.7:
            return None
        labels = probs.argmax(axis=1)
        if not white_bottom:
            labels = labels[::-1]
        ranks = [
            "".join(LABELS[i] for i in rank) for rank in labels.reshape(8, 8)[::-1]
        ]
        return re.sub("1+", lambda m: str(len(m[0])), "/".join(ranks))


class StablePlacement:
    """Accept only consecutive identical, confident board reads."""

    def __init__(self):
        self.previous = None

    def update(self, placement):
        accepted = placement if placement == self.previous else None
        self.previous = placement
        return accepted
