ARG BASE_IMAGE=docker.io/lmsysorg/sglang@sha256:bc811ac7ac68c6fca116a49750baca817b8613a30abface8a347682b55d132e3
FROM --platform=linux/arm64 ${BASE_IMAGE} AS runtime_arm64

# Apply the two source fixes on the builder CPU, including on amd64 workstations.
FROM --platform=$BUILDPLATFORM busybox:1.38.0@sha256:850f8d5ddea5167d5818f023fbbf809d9dcffc9d3c844e597e26b27b401ab7d5 AS patcher
WORKDIR /src
COPY --from=runtime_arm64 /sgl-workspace/sglang/python/sglang/srt/utils/log_utils.py utils/log_utils.py
COPY --from=runtime_arm64 /sgl-workspace/sglang/python/sglang/srt/multimodal/inkling2/processor.py multimodal/inkling2/processor.py
COPY dynamo-compat.patch /tmp/dynamo-compat.patch
RUN patch -p1 -i /tmp/dynamo-compat.patch

FROM runtime_arm64
COPY --from=patcher /src/ /sgl-workspace/sglang/python/sglang/srt/
LABEL org.opencontainers.image.title="Daedalus Dynamo Inkling-2-Mini for DGX Spark" \
      org.opencontainers.image.description="SGLang FA4, NVIDIA GB10, TP1 PP1 DP1 EP1"
