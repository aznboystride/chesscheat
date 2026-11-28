"""Download, verify and convert the searchless 270M checkpoint for local MLX inference."""

import hashlib
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

REVISION = "5df073bef89579bc76fcdb9d9e2fdf6c846b050a"
URL = f"https://huggingface.co/cstr/searchless-chess-onnx/resolve/{REVISION}"
ASSETS = {
    "actions.json": "6677eb9f9a1d464003f3b2d6ab99fba8686de9f111ca7dd77169da4de006a706",
    "bucket_values.json": "565074f7778c66796c3044e4044a4a5da8e5dfc367f3458048c9381a246fe16d",
    "270M/model_fp16.onnx": "f121286445c20e721f8a428c0e746e078d0b7686b0b034f83eaefe603f2855dc",
}
CACHE = Path.home() / "Library/Caches/chesscheat/searchless-270m"


def digest(path):
    """Return a file's SHA-256 digest without loading it into RAM."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def install():
    """Publish only verified downloads and a complete MLX weight file."""
    import mlx.core as mx
    import onnx
    from onnx import numpy_helper

    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        for asset, expected in ASSETS.items():
            dest = CACHE / Path(asset).name
            if dest.exists() and digest(dest) == expected:
                continue
            download = Path(tmp) / dest.name
            with (
                urlopen(f"{URL}/{asset}", timeout=90) as response,
                download.open("wb") as out,
            ):
                shutil.copyfileobj(response, out)
            if digest(download) != expected:
                raise ValueError(f"Checksum mismatch for {asset}")
            download.replace(dest)
        weights = {}
        graph = onnx.load(str(CACHE / "model_fp16.onnx")).graph
        for tensor in graph.initializer:
            key = tensor.name.removesuffix("_fp16")
            weights[key] = mx.array(numpy_helper.to_array(tensor)).astype(mx.float16)
        if set(weights) != {f"w{i}" for i in range(182)}:
            raise ValueError("Unexpected 270M weight layout")
        converted = Path(tmp) / "model.safetensors"
        mx.save_safetensors(str(converted), weights, {"revision": REVISION})
        converted.replace(CACHE / converted.name)
    print(f"Searchless 270M ready in {CACHE}")


if __name__ == "__main__":
    install()
