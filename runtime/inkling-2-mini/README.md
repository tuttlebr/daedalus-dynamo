# Inkling-2-Mini on Dynamo

## One GB10 with SGLang

For a single DGX Spark GB10 on Daedalus, use the compact profile. It builds a Linux ARM64 image for a CPU frontend and an aggregated SGLang worker. Tensor, pipeline, data and expert parallelism are all one. Both roles use the Dynamo adapter bundled with the pinned Inkling SGLang image.

Run these commands from the repository root.

```bash
profile=values/production/inkling-2-mini.yaml
make check-recipe "$profile"
make build "$profile"
```

The [Daedalus overlay](../../values/production/inkling-2-mini.yaml) uses eight read-only runtime directories from the existing NFS export on `192.168.1.77`. Both pods need these files at the paths specified in the overlay. On a cluster with enough local image storage, use the [model–GPU–TP recipe](../../values/thinkingmachines/inkling-2-mini/dgx-spark/tp1-pp1-dp1.yaml) as the `profile` in the same commands. That build includes all runtime libraries in the image. The profiles use distinct image tags and the same Helm release name. On Daedalus the worker reserves 34 GiB and the CPU frontend reserves 2 GiB, which fit together on the Spark. ModelExpress runs on amd64 and shares the NFS model cache.

| Setting | Value |
| --- | --- |
| Checkpoint and tokenizer | `thinkingmachines/Inkling-2-Mini` at `7a67ae2314b44ef05c87fd1d4d311c58aaeb18f6` |
| Runtime | `ai-dynamo` and `ai-dynamo-runtime` `1.8.0.dev20261119`, SGLang `0.0.0.dev1+g03fde9cc3.d20261120` |
| Precision and attention | Released NVFP4/MXFP8 experts, BF16 activations and KV, FA4 |
| Context | 524,288 combined prompt and output tokens, 524,294 internal slots for SGLang’s six-token reserve |
| Scheduling | Four running requests to support overlap within one AgentX session tree, 8,192-token prefill chunks, radix prefix caching |
| KV allocation | 128-token pages, 546,432 full-attention slots, 71,040 sliding-window slots at a 0.1301 ratio, 0.68 static memory fraction |
| Mamba cache | 920 entries |

The Dockerfile applies two fixes to the pinned sources. It loads Python’s logging configuration module in spawned SGLang processes, and it maps the checkpoint’s Jinja image placeholder to SGLang’s native image slot inside the image frame. Dynamo’s SGLang chat processor renders the pinned template and uses the `inkling2` tool parser and `inkling` reasoning parser. The graph uses the numeric version `1.8.0` for the operator’s `runtimeVersionOverride`.

A rollout uses the repository’s ModelExpress startup ConfigMap and the release’s RWX model-cache PVC. The worker reads the revision-specific snapshot after ModelExpress finishes downloading it. The namespace must have the repository’s `hf-token-secret`, and the registry must contain the selected build tag before the operator can pull it. Gateway publication is disabled in both profiles.

### GB10 validation on Daedalus

For exactly one named tool call, set `parallel_tool_calls: false`. With parallel
calls enabled, the GB10 frontend can return more than one call to the named
function. Return a distinct result for each call ID and check the continuation.
In the GB10 trials, it sometimes ignored the tool result.

The single-GB10 build handled text, images and streamed tool calls over TCP
with file discovery. At a 262,144-token window, a request with 262,143 uncached
input tokens and one output token took 169.73 s. This check did not exercise
the operator-managed ModelExpress rollout.

At AgentX session concurrency one, the production frontend served 49 matched
turns per window. Client p95 time to first token was 12.99 s at 262,144 tokens
and 12.92 s at 524,288 tokens. A retrieval with 524,287 uncached input tokens
and one output token took 631.9 s on the 524K worker. See
`Inkling-2-Mini/sglang/CONTEXT-524K.md` in the `kernel-optimization` checkout.

The standalone SGLang reference measured 11.67 s and 11.76 s p95 time to first token at AgentX session concurrency one. The workload and settings are in that checkout’s `Inkling-2-Mini/sglang/RESULTS.md`. [SGLang model recipe](https://docs.sglang.io/cookbook/autoregressive/ThinkingMachines/Inkling-2-Mini)

## Two L40S GPUs with vLLM

The [L40S recipe](../../values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml) creates the release `mx-inkling-2-mini-l40s-tp2`. One amd64 worker requests both GPUs and runs TP2, PP1 and DP1. The CPU frontend uses a derivative of the worker image. ModelExpress downloads the pinned Inkling support files into a release-specific RWX cache. The worker fetches the [GGUF text weights](#gguf-text-weights-on-l40s) into a separate directory on the same volume.

The image derives from the measured SM89 vLLM build with shared-loop attention. The Dynamo worker serves 524,288 combined prompt and output tokens, with four sequence slots, 8,192-token prefill chunks, 90% GPU memory utilization and the checkpoint's default BF16 KV cache. The CPU chat processor uses Inkling's tokenizer, template, reasoning parser and tool parser. With the original checkpoint, the standalone worker measured 4.135 s p95 time to first token at two AgentX sessions with the earlier 262,144-token window. See `Inkling-2-Mini/kernels/l40s/RESULTS.md` in the `kernel-optimization` checkout.

Check the recipe and build the worker image from the repository root.

```bash
profile=values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml
make check-recipe "$profile"
make build "$profile"
```

The build installs the pinned amd64 Dynamo adapter and runtime `1.8.0.dev20261125`. It adapts the frontend output processor to the pinned vLLM API and defers imports used by Dynamo's optional benchmark scheduler. Image requests use text-prefix routing because this Dynamo runtime expects an unprefixed image digest and vLLM 0.34 supplies tagged media cache keys. Publish this image to the configured registry before deploying the release.

Tests with the original checkpoint covered text, image input, automatic tool definitions
and streaming against a simulated worker. In the deployed TP2 configuration,
the frontend advertised 524,288 tokens. It retrieved the requested value from
524,287 uncached input tokens in one output token in 84.6 seconds. Streaming
chat also worked through Switchyard from a non-node LAN client.

### Per-request progress on L40S

While the model reasons privately, the vLLM chat processor can emit only
`llm_metrics` annotations. The [frontend patch](generation-progress.patch)
reads those counts and the metrics on visible chunks before the Responses
converter discards them. Switchyard opts in on streaming `/v1/responses`
requests with one `x-daedalus-progress: 1` header. After the normal opening
events, it can receive an extra SSE data frame such as
`{"type":"daedalus.generation","output_tokens":17}`.

The count belongs to this request. The first advance is immediate. Later
advances emit at most once per second. Idle streams, repeated counts and
usage summaries produce no signal. Queueing and prefill still rely on the
caller's timeout before the first token. The frame carries no reasoning, token
IDs or content and leaves the Responses sequence numbers unchanged.
Requests without the header keep the standard stream.

The [build script](build-frontend-wheel.sh) pins the
[Dynamo source](https://github.com/ai-dynamo/dynamo/tree/edd7641500a60c63cc34859f594cae8a9773b1f3)
for the worker's nightly. On Ubuntu 24.04 amd64 use Rust 1.96.1 via rustup,
uv, build-essential, cmake, pkg-config, libclang-18-dev (including the
Clang 18 headers), libssl-dev and protobuf-compiler. The script uses Python
3.14.3, maturin 1.17.3, patchelf 0.19.3.0 and protoc-wheel-0 30.2 in a
temporary virtual environment.
Run `bash runtime/inkling-2-mini/build-frontend-wheel.sh --test` for the
patch and counter tests alone. For a rebuild use a fresh frontend tag.

```bash
runtime=runtime/inkling-2-mini
wheels=$(mktemp -d)
bash "$runtime/build-frontend-wheel.sh" "$wheels"
image=daedalus.ddns.me:5050/btuttle/daedalus-dynamo-inkling-vllm:frontend-$(date -u +%Y%m%d%H%M%S)
docker buildx build --load --network none --platform linux/amd64 \
  --build-context wheel="$wheels" \
  --build-arg WHEEL_SHA256="$(sha256sum "$wheels"/*.whl | cut -d' ' -f1)" \
  -t "$image" -f "$runtime/frontend.Dockerfile" "$runtime"
docker run --rm --pull=never --network none --entrypoint python3 \
  -v "$PWD/$runtime/test_generation_progress.py:/test.py:ro" "$image" -B /test.py
```

The frontend Dockerfile replaces only the native extension. The Python packages
retain their nightly versions. The native module reports its Cargo version
`1.8.0`. The image labels identify the source revision and wheel digest.
The test runs concurrent synthetic Responses streams without a worker.
After publishing and verifying the signed image, pin the registry digest in
`frontend.image` and run `make check-recipe "$profile"` with the L40S profile.
Keep `model.image` unchanged for a frontend-only rollout. Check the frontend's
`/metrics` endpoint for zero `dynamo_frontend_active_requests` before
replacing it. To revert, restore the previous frontend
digest or remove the override to use the stock worker image.

### GGUF text weights on L40S

Clients send `thinkingmachines/Inkling-2-Mini` to the inference Gateway or
the Dynamo frontend. Switchyard’s local client uses that same ID. The
[recipe](../../values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml)
selects two independently pinned sources.

- `worker.inklingGguf` selects the [OBLITERATUS IQ4_NL file](https://huggingface.co/OBLITERATUS/Inkling-2-Mini-OBLITERATED/tree/c36a0ec6815b53feb95be185bdab6fac0241bcc0).
  The worker verifies the SHA-256 on every start. It downloads only that
  file on a cache miss. It runs no code from the model repository.
- `model.id` and `modelexpress.modelRevision` identify the original [Inkling
  snapshot](https://huggingface.co/thinkingmachines/Inkling-2-Mini/tree/7a67ae2314b44ef05c87fd1d4d311c58aaeb18f6).
  It provides the tokenizer, template, processor, vision encoder, model
  configuration and DSpark draft. The worker reads the original text tensor
  headers to check shapes and types.

The [loader](../../charts/dynamo-model/files/inkling_gguf.py) maps all 704
GGUF tensors into the looped model. It restores the query order across
passes, flips static convolution filters and interleaves gate and up rows.
The [expert projections](../../charts/dynamo-model/files/inkling_gguf_moe.py)
expand the IQ4_NL codes and the first six layers’ Q5_1 down projections.
They retain the FP16 scales and minima, reconstruct BF16 weights in blocks
of 32 columns and accumulate products in FP32. The installed vLLM build
handles routing, activation, combining experts and tensor parallelism.

The [startup script](../../charts/dynamo-model/templates/_inkling-gguf.tpl)
checks the vLLM sources and patched result in the worker container. A wrong
digest, missing support file, incompatible image or unmapped tensor stops
startup. To qualify a new release, compare the tokenizer and model dimensions,
check the projections on both ranks against GGUF decoding, then verify image
input, a streamed tool call and its continuation through the frontend.
Confirm the advertised 524,288-token limit and test the gateway and Switchyard
from a non-node LAN client. The application uses the same public ID for
different weights, so verify the file digest and worker loading event too.

To check how the installed loader reconstructs the experts, run the
[CPU comparison](verify_gguf.py) from the Dynamo repository root. Set
`context` and `worker` to the selected cluster context and worker pod.
Set `checkpoint` to the verified GGUF file path inside the worker. The
comparison samples one expert per shard in every layer and checks gate,
up and down weights against the GGUF decoder before matrix multiplication.

```bash
kubectl --context "$context" -n daedalus-dynamo exec -i "$worker" -c main -- \
  python3 -B - "$checkpoint" < runtime/inkling-2-mini/verify_gguf.py
```

For startup timing use the outer `Model loading took` event on each rank.
The stock loader starts its internal timer when it iterates the original
checkpoint. The GGUF loader bypasses that iterator, so the inner
`Loading weights took` value can include elapsed host uptime.

Before an upgrade, save the Helm revision, current values, routes and catalog.
Compare the host and container GPU driver versions. Check the host paths
listed in the CDI specification, including the NVIDIA persistence socket
when present. Confirm the worker has no active or waiting requests.
One worker holds both GPUs. Its replacement
can leave the frontend temporarily without a model. Wait for the exact ID
in `/v1/models` before sending a request. To go back, roll back the model
release to the saved revision, restore any withdrawn gateway route and
refresh the catalog. Keep the shared cache and the base route in place.

### Codex adapter on L40S

The L40S recipe serves only `thinkingmachines/Inkling-2-Mini`. When migrating
an earlier installation, check clients for explicit `inkling-codex` requests.
Remove its separate HTTPRoute and refresh the catalog. Upgrade with the
resolved recipe and fresh Helm values to remove the adapter resource and its
kernel configuration. Check that the old ID is absent at both discovery
endpoints. After validating generation and the rollback copy, remove only
the retired adapter directory from the shared cache. The base route,
release and Service names stay the same.

### Speculative decoding on L40S

The support snapshot includes the three-layer DSpark draft in `mtp.safetensors`.
The draft proposes seven tokens from a single anchor. vLLM verifies the
proposals against the GGUF target. A verification step can emit several tokens. To time an isolated
request, divide the worker's decode time by its output tokens after the
first. The inter-token histogram counts steps.

The worker schedules up to 8,192 tokens in one batch. This lets a typical
Agent tool result fit in one prefill pass when the other sessions are idle.
It schedules the next batch after the current one finishes. This limits how
many sliding-window blocks the scheduler must reserve during long prefills.
All four sequence slots remain available. They share the KV pool.

When changing this configuration, check cold and warm prompts separately.
Verify correct natural stops. Exercise four concurrent long
histories and check their prefix hits and preemptions. Confirm that the target
still accepts 524,287 input tokens and one output token. A draft with few
accepted tokens can make generation slower.

To return to single-token decoding, remove
`worker.vllmOptions.speculative-config` and
`worker.vllmOptions.no-async-scheduling`, then set
`worker.vllmOptions.max-num-batched-tokens` to `4096`. Preview this
configuration from the Dynamo repository root.

```bash
profile=values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml
make render "$profile" HELM_ARGS='--set worker.vllmOptions.speculative-config=null --set worker.vllmOptions.no-async-scheduling=null --set worker.vllmOptions.max-num-batched-tokens=4096'
```

### Prefill graphs for cached prompts

The L40S worker captures separate CUDA graphs for prefill batches up to
1,280 tokens. A cached conversation can have a long history and a short
uncached suffix. Replaying these graphs reduces the launch overhead for
that suffix. Larger prefills still use the 8,192-token batch limit.
The decode graph sizes and the combined 524,288-token limit stay fixed.

Extra graphs consume GPU memory and increase startup time. After changing
the table, check the worker’s KV capacity, then replay full-window and
concurrent prompts through the Dynamo frontend. To restore the image’s
default prefill sizes, remove the `prefill_cudagraph_capture_token_sizes`
entry and omit `compilation-config` if it is empty.

### L40S attention and experts

The two L40S GPUs share the same [worker profile](../../values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml).
Selecting `l40s-tp2` for `worker.inklingKernelProfile` applies the
[kernel patch](../../charts/dynamo-model/files/inkling-l40s-tp2.patch) to
the vLLM worker. The selected path depends on the weights.

- Full attention can batch one to four requests with different-length
  continuations. For a prefill with at least one query of 22 or more
  tokens and up to 8,192 tokens in total, a Triton program reads one
  page index per 64 keys. Within each request the longest causal tiles
  launch first. Short continuations use smaller tiles to spread the
  work across the GPU. The worker checks the BF16 layout and the page
  count before using 32-bit element offsets.
- When each slot verifies eight tokens, the full-attention kernel keeps
  the original 35 KV splits for one request and 17 for two through four.
  It reads the two 64-key pages in each reduction tile with one pipeline
  stage. The GPU can evict those keys and values first because the step
  reads each tile once. The output stays in FP32 until the same split
  reduction. Sliding windows, draft attention and other layouts keep
  the bundled implementation.
- For the original NVFP4 and MXFP8 projections, each local expert uses
  one warp at 8, 16, 24 or 32 input rows to
  collect its routed slots into eight-row blocks. This covers one to four
  requests verifying seven DSpark proposals each. Nonlocal slots receive
  no expert output. The original route weights and combine step still apply.
- For the original weights, Humming chooses its NVFP4 tiles from the expected number
  of local slots, four per token on each rank. Both projections use two
  thread blocks per SM. Batches of 689–1,392 tokens use 32-row tiles.
  Larger batches through the recipe limit of 8,192 use 64-row tiles.
  The worker keeps the original K partition, FP32 accumulation and MXFP8
  projection schedules.
- The expert activation covers 1,152 columns per row. At the four
  verification sizes and from 512 input tokens up, two adjacent programs
  process 1,024 and 128 columns with the same SiTU function. The last
  program reads exactly the remaining columns.

Triton can generate extra attention variants as prompt lengths and
padding change. The profile lets the attention kernels reuse code across
different alignments of the sequence length array, token counts and the
log-sum-exp stride. It does the same for the split merge's token counts.
The tensor data types, head and page layout checks and specialization of
the matrix loads stay in place. After a runtime upgrade, repeat a cold
request at a non-aligned length and compare the generated instructions
and output bits before retaining these settings.

The [installer](../../charts/dynamo-model/templates/_inkling-l40s-tp2.tpl)
checks the original files, stages the edits together and checks every
result before replacing files in the worker. An unknown source version
skips the profile. If a replacement fails, the installer restores the
original files. It stops startup if restoration fails. The model cache
and frontend remain unchanged. After an image upgrade, look for
`Using Inkling L40S TP2 kernels` in the worker log.

To check the packaged patch against an image, point `INKLING_OPS_DIR`
at the original `vllm/models/inkling2/nvidia/ops` directory copied from
that image. Run the following test from the Dynamo repository root.
It applies the rendered installer twice in a temporary directory and
compiles the resulting Python files. Before updating either set of hashes,
compare both GPU ranks against the bundled kernels. Check attention output
and log-sum-exp values on partially filled pages and compare only local
expert rows.

```bash
INKLING_OPS_DIR=/path/to/ops python3 -m unittest discover -s tests -p test_inkling_l40s_kernels.py
```

To preview the bundled attention kernels, run the following command.
The GGUF projection code remains active.

```bash
profile=values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml
make render "$profile" HELM_ARGS='--set worker.inklingKernelProfile=null'
```

### L40S LoRA kernels

The optional `worker.loraAdapter.kernelProfile: inkling-l40s-r32` applies
to the original checkpoint with a rank-32 adapter. It is disabled for GGUF.
The [Triton settings](../../charts/dynamo-model/files/inkling-l40s-r32.yaml)
cover the rank-32 attention projections in this vLLM build. Through 127
rows they divide the input into 256-column partitions, six for a width
of 1,536 and nine for 2,304. Seven proposals plus an anchor occupy eight
rows per request. Larger prefills retain eight splits and 32-column K
tiles. Packed projections have more parallel work per row, so they
switch to 128-row shrink tiles at 512 rows. Single projections switch
above 1,536. Expansion keeps the original logits tile at all sizes.

vLLM selects the nearest entry at each level of the table. Pin both
sides of a batch threshold when editing the file. Check both packed
and single projections, mixed requests and the first batch size
above each threshold. The shrink path uses FP32 atomic additions.
Check its variation against repeated runs of the same build and compare
expansion results with a shared FP32 reduction.

Inkling multiplies by the base weights itself, then calls vLLM to add the
adapter output. The [worker patch](../../charts/dynamo-model/files/inkling-l40s-r32.patch)
lets vLLM add directly to a contiguous BF16 output. Strided views still use
a temporary. Both model IDs keep their own selection and share the same
unmodified weights.

At startup the [worker](../../charts/dynamo-model/templates/_inkling-l40s-r32.tpl)
checks the SHA-256 of the installed helper and the patched result. It replaces
the file only in the container's writable layer. If the image has an unknown
helper or the patch fails, startup logs a warning and uses the runtime defaults.
After an image change, check for `Using Inkling BF16 LoRA accumulation` and
both `Using tuned LoRA kernel configs` messages. Rerun the two-rank numerical
and serving tests before updating either digest.

For an adapter-enabled recipe, omit `worker.loraAdapter.kernelProfile` to
use the bundled kernels. Check the base and adapter IDs separately after
a worker replacement.

## Measuring suffix reuse after context edits

The [context edit measurement](../../scripts/measure_context_edits.py) accepts
one JSON object per request, including turns without edits. Supply a `case`
label and three arrays of rendered token IDs. `previous` is the preceding input
on the same worker and cache scope, or an empty array on a cold turn.
`before_edit` restores the newly archived receipts in the current request.
`after_edit` is the request the backend actually received. Keep the current
schemas, steering and new results identical in the two versions.

For text Chat payloads, supply the local checkpoint directory and use `null` for
a cold previous request. Pass the same template kwargs as the serving frontend.

```bash
python3 scripts/measure_context_edits.py --tokenizer /path/to/pinned/snapshot synthetic-chat.jsonl
```

The denominator counts prefilled tokens under ideal prefix reuse of the previous
input. The aligned count credits the part of the unchanged suffix already present
at its original location. The ceiling allows its longest matching contiguous
token sequence anywhere in that input, including coincidental matches. A changed
tool menu can separate the two counts. The estimate assumes one resident prior
input and excludes generated tokens, block alignment and eviction. To measure
actual savings, compare engine counters, exact answers and time to completion
on matched workers with the same placement and load.
