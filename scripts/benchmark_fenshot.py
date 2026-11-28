"""Measure synchronized, warmed M1 GPU and optional live screen capture timings."""

import argparse
import json
import sys
import time
from functools import partial
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from chesscheat.recognition.fenshot import Fenshot


def measure(fn, n):
    for _ in range(5):
        fn()
    times = []
    for _ in range(n):
        start = time.perf_counter()
        fn()
        times.append(1000 * (time.perf_counter() - start))
    return {
        "samples": n,
        "median_ms": float(np.median(times)),
        "p95_ms": float(np.percentile(times, 95)),
        "fps": 1000 / float(np.mean(times)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--box", nargs=4, type=int, help="Visible board bounds in screen points"
    )
    parser.add_argument("--samples", type=int, default=200)
    parser.add_argument(
        "--boards",
        type=int,
        choices=[1, 64],
        default=1,
        help="Also time a throughput batch of 64 full boards",
    )
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    import chess

    from chesscheat.assist.searchless import SearchlessScorer

    f = Fenshot()
    mx = f.mx
    paths = sorted((ROOT / "tests/fixtures/boards").glob("*/*.png"))
    images = [
        np.asarray(Image.open(p).convert("RGBA"))[..., [2, 1, 0, 3]].copy()
        for p in paths
    ]
    report = {
        "device": mx.device_info()["device_name"],
        "gpu_backend": "MLX Metal",
        "squares_per_board": 64,
    }
    with mx.stream(mx.gpu):
        tiles = f.tiles(mx.array(images[0]))
        mx.eval(tiles)
        report["64_squares_gpu"] = measure(
            lambda: mx.eval(f.predict(tiles)), args.samples
        )
        report["512px_image_to_placement"] = measure(
            lambda: f.read(images[0], True), args.samples
        )
        if args.boards == 64:
            batches = [f.tiles(mx.array(images[i % len(images)])) for i in range(64)]
            many = mx.concatenate(batches)
            mx.eval(many)
            batch = measure(lambda: mx.eval(f.predict(many)), min(15, args.samples))
            batch["batches_per_s"] = batch.pop("fps")
            batch["boards_per_s"] = 64 * batch["batches_per_s"]
            report["4096_squares_gpu"] = batch
    if args.box:
        from chesscheat.capture.board_crop import BoardCrop

        grab = BoardCrop(args.box).grab
        if not f.read(grab(), True):
            raise RuntimeError("Unrecognized benchmark board")
        report["screen_capture"] = measure(grab, args.samples)

        def read():
            if not f.read(grab(), True):
                raise RuntimeError("Lost the benchmark board")

        report["screen_to_placement"] = measure(read, args.samples)
    scorer = SearchlessScorer()
    board = chess.Board()
    report["searchless"] = {}
    for square in ("e2", "g1", "d4"):
        if square == "d4":
            board = chess.Board("6k1/5ppp/8/8/3Q4/8/5PPP/6K1 w - - 0 24")
        moves = [
            m.uci()
            for m in board.legal_moves
            if chess.square_name(m.from_square) == square
        ]
        report["searchless"][square] = {
            "moves": len(moves),
            **measure(partial(scorer.score, board.fen(), moves), min(args.samples, 30)),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
