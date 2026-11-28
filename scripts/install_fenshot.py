"""Install the pinned FENshot checkpoint for local GPU inference."""

import hashlib
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chesscheat.recognition.fenshot import MODEL, REVISION, SHA256


def install():
    if MODEL.exists() and hashlib.sha256(MODEL.read_bytes()).hexdigest() == SHA256:
        return
    url = f"https://raw.githubusercontent.com/scoriiu/fenshot/{REVISION}/packages/fenshot/model/chess-tiles-v2.onnx"
    with urlopen(url, timeout=45) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("FENshot download checksum mismatch.")
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=MODEL.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(MODEL)


if __name__ == "__main__":
    install()
    print(f"FENshot ready in {MODEL}")
