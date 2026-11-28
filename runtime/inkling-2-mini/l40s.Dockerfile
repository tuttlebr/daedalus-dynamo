ARG BASE_IMAGE=daedalus.ddns.me:5050/btuttle/kernel-optimization/inkling-l40s@sha256:283e897a5d60dcdd0f9795b9ea940f094a41165ddd1d76dcab2a7b0d25095ffb
FROM ${BASE_IMAGE}
RUN python3 -c 'from importlib.metadata import version; print("\n".join(f"{p}=={version(p)}" for p in ("vllm", "torch", "triton", "transformers", "numpy")))' > /tmp/inkling-engine.txt \
 && python3 -m pip install --no-cache-dir -c /tmp/inkling-engine.txt \
    'https://pypi.nvidia.com/ai-dynamo/ai_dynamo-1.8.0.dev20261125-py3-none-any.whl#sha256=5f8c229f9648aa72c96c4ed7862e6c76f8d8f70a31aaa6801f5e25162318804b' \
    'https://pypi.nvidia.com/ai-dynamo-runtime/ai_dynamo_runtime-1.8.0.dev20261125-cp311-abi3-manylinux_2_28_x86_64.whl#sha256=f9b13b7ce72546bc9d12f147db70c965439bb367ab6387d6664c91b90831f00b' \
 && rm /tmp/inkling-engine.txt

# Adapt the frontend output-processor API and defer benchmark-only KV imports
# so the pinned vLLM 0.34 serving worker can load.
COPY l40s-dynamo.patch /tmp/l40s-dynamo.patch
RUN patch -d "$(python3 -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" -p1 < /tmp/l40s-dynamo.patch \
 && rm /tmp/l40s-dynamo.patch
