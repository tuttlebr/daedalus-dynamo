ARG BASE_IMAGE=docker.io/lmsysorg/sglang@sha256:bc811ac7ac68c6fca116a49750baca817b8613a30abface8a347682b55d132e3
FROM --platform=linux/arm64 ${BASE_IMAGE} AS runtime_arm64

# Apply the two source fixes on the builder CPU, including on amd64 workstations.
FROM --platform=$BUILDPLATFORM busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec AS patcher
WORKDIR /src
COPY --from=runtime_arm64 /sgl-workspace/sglang/python/sglang/srt/utils/log_utils.py utils/log_utils.py
COPY --from=runtime_arm64 /sgl-workspace/sglang/python/sglang/srt/multimodal/inkling2/processor.py multimodal/inkling2/processor.py
COPY dynamo-compat.patch /tmp/dynamo-compat.patch
RUN patch -p1 -i /tmp/dynamo-compat.patch

FROM runtime_arm64
COPY --from=patcher /src/ /sgl-workspace/sglang/python/sglang/srt/
LABEL org.opencontainers.image.title="Daedalus Dynamo Inkling-2-Mini for DGX Spark" \
      org.opencontainers.image.description="SGLang FA4, NVIDIA GB10, TP1 PP1 DP1 EP1"
