# syntax=docker/dockerfile:1
# Preserve the audited Dynamo/vLLM pair on both frontend and GPU architectures.
FROM nvcr.io/nvidia/ai-dynamo/vllm-runtime:1.8.0@sha256:1f14c8c30c9d67b1d34ffd9df2b56749280c3387614360c5a83105b56788f315
USER root

COPY patch_tool_handoff.py /opt/muse-glimmer/patch_tool_handoff.py
RUN python3 /opt/muse-glimmer/patch_tool_handoff.py
COPY test_tool_handoff.py /opt/muse-glimmer/test_tool_handoff.py

LABEL io.daedalus.muse-glimmer.fix="dynamo-1.6.1-streaming-tool-handoff-v1"
USER dynamo
