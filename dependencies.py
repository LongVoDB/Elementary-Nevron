"""Load the project's pinned offline chart packages into this Python process."""

import hashlib
import sys
import tempfile
import zipfile
from pathlib import Path


WHEELS = {
    "plotly-6.5.0-py3-none-any.whl": "5ac851e100367735250206788a2b1325412aa4a4917a4fe3e6f0bc5aa6f3d90a",
    "narwhals-2.12.0-py3-none-any.whl": "baeba5d448a30b04c299a696bd9ee5ff73e4742143e06c49ca316b46539a7cbb",
    "packaging-25.0-py3-none-any.whl": "29572ef2b1f17581046b3a2227d5c611fb25ec70ca1ba8554b24b0e69331a484",
}


def _load_bundled_packages():
    vendor = Path(__file__).resolve().parent / "vendor"
    installed = tempfile.TemporaryDirectory(prefix="nevron-charts-")
    try:
        for filename, checksum in WHEELS.items():
            path = vendor / filename
            if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
                raise RuntimeError(f"The bundled chart package {filename} failed its checksum.")
            with zipfile.ZipFile(path) as wheel:
                wheel.extractall(installed.name)
    except BaseException:
        installed.cleanup()
        raise
    # Plotly opens its validator database using a real filesystem path.
    sys.path.insert(0, installed.name)
    return installed


_packages = _load_bundled_packages()
