# syntax=docker/dockerfile:1
# Preserve the audited Dynamo/vLLM pair on both frontend and GPU architectures.
FROM nvcr.io/nvidia/ai-dynamo/vllm-runtime:1.7.1@sha256:f70cd0b08c07961e6dde0e8732ff654ea26fd4367a429f28c1f9f90bb92197a2
USER root

COPY patch_tool_handoff.py /opt/muse-glimmer/patch_tool_handoff.py
RUN python3 /opt/muse-glimmer/patch_tool_handoff.py
COPY test_tool_handoff.py /opt/muse-glimmer/test_tool_handoff.py

LABEL io.daedalus.muse-glimmer.fix="dynamo-1.6.1-streaming-tool-handoff-v1"
USER dynamo
