FROM daedalus.ddns.me:5050/btuttle/daedalus-dynamo-inkling-vllm@sha256:d81f83c4eba9480f39c31343e8b8fdc4fb47275361e64ccdc2bb13cca7f98459
LABEL me.ddns.daedalus.dynamo.source="https://github.com/ai-dynamo/dynamo/tree/edd7641500a60c63cc34859f594cae8a9773b1f3"

# Keep the nightly Python packages, parser adaptations and installed versions.
# Only the CPU frontend needs the patched HTTP service.
ARG WHEEL_SHA256
LABEL me.ddns.daedalus.dynamo.wheel.sha256="${WHEEL_SHA256}"
RUN --mount=type=bind,from=wheel,target=/wheels python3 -B - <<'PY'
import hashlib
import os
import shutil
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZipFile

def verify(path, expected):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise SystemExit(f"Unexpected digest for {path.name}")

wheel, = Path("/wheels").glob("*.whl")
verify(wheel, os.environ["WHEEL_SHA256"])
extension = "dynamo/_core.abi3.so"
installed = distribution("ai-dynamo-runtime").locate_file(extension)
verify(installed, "ebc95b9885e289ce4217268c80ae8eddb498bdf4174afa81ba1629082d5f66ed")
with ZipFile(wheel) as archive:
    with archive.open(extension) as source, installed.open("wb") as target:
        shutil.copyfileobj(source, target)

from dynamo._core import HttpService
PY
