#!/usr/bin/env bash
# Run with --test for a fast check or an output directory to build the wheel.
set -euo pipefail
target=${1:?Pass --test or the wheel output directory}
if [[ $target != --test ]]; then
    mkdir -p "$target"
    target=$(realpath "$target")
fi

here=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

# Match the ai-dynamo-runtime 1.8.0.dev20261125 nightly in l40s.Dockerfile.
revision=edd7641500a60c63cc34859f594cae8a9773b1f3
curl -fsSL --retry 2 "https://codeload.github.com/ai-dynamo/dynamo/tar.gz/$revision" -o source.tgz
echo '3961e819e8d2ad1f951c1482145d888c0c17e0f3e8096e3d1e8586cf4df7d308  source.tgz' | sha256sum -c -
tar -xzf source.tgz --strip-components=1 --no-same-owner
patch -p1 -F0 < "$here/generation-progress.patch"

export RUSTUP_TOOLCHAIN=1.96.1
rustc --edition 2024 --test lib/llm/src/http/service/generation_progress.rs -o test-progress
./test-progress
if [[ $target == --test ]]; then
    exit 0
fi

uv venv --python 3.14.3 .venv
source .venv/bin/activate
uv pip install maturin==1.17.3 patchelf==0.19.3.0 protoc-wheel-0==30.2
cd lib/bindings/python
maturin build --locked --release --out "$target" \
    --features kv-indexer,slot-tracker,select-service,mm-routing,ais-forward-pass,request-trace-s3,nvtx
