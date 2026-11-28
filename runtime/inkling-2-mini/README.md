# Inkling-2-Mini on Dynamo

## One GB10 with SGLang

Use the compact profile on Daedalus. It builds a Linux ARM64 image for a CPU frontend and one aggregated SGLang worker on one DGX Spark GB10. Tensor, pipeline, data and expert parallelism are all one. Both roles use the Dynamo adapter bundled with the pinned Inkling SGLang image.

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

For a deployment probe that expects exactly one named tool call, set
`parallel_tool_calls: false` on that request. A November 24 capture from the
GB10 frontend returned two calls to the named function and finished with
`tool_calls`. To verify parallel calls, request two independent lookups, return
a distinct result for each call ID, and check that the continuation uses both.
Check the continuation even when single-call selection passes. The recorded
trials also saw an intermittent failure to use the tool result.

On 2026-11-24, two temporary pods on `daedalus-06` ran the bundled Dynamo modules with the two build fixes. The frontend had no GPU device and the worker had one GB10. Their TCP request path returned `27` for the subtraction fixture and `red` for the image fixture. Streaming returned the tool call `lookup_color({"name":"red"})`. The completions endpoint accepted 262,143 uncached prompt IDs and generated one token in 169.73 s. The probes used the existing pinned checkpoint and file discovery. Kubernetes also accepted the rendered graph in a server-side dry run. An operator-managed rollout with ModelExpress is a separate qualification step.

On 2026-11-25, the production Dynamo frontend served 49 matched AgentX turns at session concurrency one with each capacity. Client p95 time to first token was 12.99 s at 262,144 tokens and 12.92 s at 524,288 tokens. The temporary 524K worker also returned the correct lookup for 524,287 uncached prompt tokens plus one output token in 631.9 s. [Dynamo benchmark and boundary check](../../../kernel-optimization/Inkling-2-Mini/sglang/CONTEXT-524K.md)

The standalone SGLang reference measured 11.67 s and 11.76 s p95 time to first token at AgentX session concurrency one. [Measured workload and configuration](../../../kernel-optimization/Inkling-2-Mini/sglang/RESULTS.md) · [SGLang model recipe](https://docs.sglang.io/cookbook/autoregressive/ThinkingMachines/Inkling-2-Mini)

## Two L40S GPUs with vLLM

The [L40S recipe](../../values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml) creates the private release `mx-inkling-2-mini-l40s-tp2`. One amd64 worker requests both GPUs and runs TP2, PP1 and DP1. The CPU frontend and worker use the same image. ModelExpress downloads the pinned Inkling revision into a release-specific RWX cache, and both roles can read that snapshot.

The image derives from the measured SM89 vLLM build with shared-loop attention. The Dynamo worker serves 524,288 combined prompt and output tokens, with four sequence slots, 4,096-token prefill chunks, 90% GPU memory utilization and the checkpoint's default BF16 KV cache. The CPU chat processor uses Inkling's tokenizer, template, reasoning parser and tool parser. The standalone worker measured 4.135 s p95 time to first token at two AgentX sessions with the earlier 262,144-token window. [Standalone L40S benchmark](../../../kernel-optimization/Inkling-2-Mini/kernels/l40s/RESULTS.md)

Check the recipe and build its image from the repository root.

```bash
profile=values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml
make check-recipe "$profile"
make build "$profile"
```

The build installs the pinned amd64 Dynamo adapter and runtime `1.8.0.dev20261125`. It adapts the frontend output processor to the pinned vLLM API and defers imports used by Dynamo's optional benchmark scheduler. Image requests use text-prefix routing because this Dynamo runtime expects an unprefixed image digest and vLLM 0.34 supplies tagged media cache keys. Publish this image to the configured registry before deploying the release.

Helm lint and Kubernetes server-side validation passed. In the built image, the worker parsed the rendered engine arguments and the CPU frontend loaded the checkpoint's tokenizer and parsers. The frontend processed text and image requests, accepted an automatic tool definition and streamed responses from a simulated worker.

On 2026-11-26 UTC, Helm revision 2 ran the TP2 worker on `daedalus-03`. The Dynamo frontend advertised 524,288 tokens. A request with 524,287 uncached prompt tokens retrieved the expected code (`641`) in one output token in 84.6 seconds. A non-node LAN client on `daedalus-07` also completed a streaming chat through the existing Switchyard NodePort 30260.
