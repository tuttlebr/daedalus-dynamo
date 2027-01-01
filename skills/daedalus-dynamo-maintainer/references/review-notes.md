# Maintenance decisions

Use these dated findings to recognize an already reviewed input. Replace a finding
when a new source revision, reproduced failure, or qualification result changes it.

## Inkling L40S TP2 GGUF on 2027-01-01

The [L40S recipe](../../../runtime/inkling-2-mini/README.md#gguf-text-weights-on-l40s)
keeps the original serving name and processor snapshot. Match the worker's
GGUF checksum and both ranks' tensor inventory to the selected text weights.
The LoRA measurements below apply to the previous recipe. Check the current
draft, image input and tool continuation separately. Before replacing the
worker, compare the loaded driver, host libraries and CDI mount sources.
An already running worker can serve while new GPU containers fail to start.

## Inkling L40S TP2 LoRA on 2026-12-13

The [kernel profile](../../../runtime/inkling-2-mini/README.md#l40s-lora-kernels)
applied to the rank-32 recipe. The installed SM89 attention code calls
vLLM's LoRA helper after its own base projection. Changing the generic
linear wrapper misses those calls. Launch settings alone reduced Codex time
per token by 4.4% in the main sample and 3.6% on fresh prompts. Adding direct
BF16 accumulation brought the reductions to 7.4% and 6.2%. Check timings
and numerical agreement on each shard, including mixed base and adapter
batches. Recheck the source digest, alignment and kernel table lookup after
an engine, adapter or parallelism change. A discoverable model can still
lack a context limit until the next gateway catalog refresh.

The embedded DSpark draft is independent of the kernel profile. On this
checkpoint, seven proposals share a block with an anchor. Check that the
snapshot contains `mtp.safetensors`. Count the tokens vLLM actually emits
on both model IDs. Verify natural stops, cold and warm histories, available
KV capacity and the full context limit before changing the draft. With
8,192-token batches, also check concurrent 156k-token histories. Allowing
two batches in flight can evict their sliding-window state.

## Dynamo Operator 1.8.0 reviewed on 2026-12-19

The [controller upgrade](../../../README.md#upgrade-the-dynamo-operator)
uses KAI v0.19.1, Grove v0.2.1-beta1 and Dynamo 1.7.1 as the intermediate
release from 1.6.x. A Helm dry run can render a direct jump to 1.8, but the
upgrade-path Job runs only during the actual upgrade. Keep the adjacent
minor steps and check Grove's conversion webhook before starting Dynamo.
When updating the [pins](../../../config/stack-versions.env), compare the
[chart compatibility matrix](https://github.com/ai-dynamo/dynamo/blob/v1.8.0/deploy/helm/charts/platform/README.md#kai-scheduler-and-grove-configuration)
and rerun the [upgrade tests](../../../tests/test_operator_upgrade.py).

The operator preserves existing graph origins. Test both an update to the
existing graph and a fresh creation with server-side dry runs. The model
chart submits v1alpha1 graphs, which 1.8 converts with a deprecation warning.
Qualify a v1beta1 chart migration separately before the alpha API is removed.
Changing the operator leaves the recipe's engine and frontend pins intact.

## Dynamo 1.7 runtime review on 2026-11-28

| Affected configuration | Decision and verification |
| --- | --- |
| [Shared vLLM recipes](../../../values/_shared/vllm.yaml) on [A30](../../../values/_hardware/a30.yaml) and [L40S](../../../values/_hardware/l40s.yaml) | The shared image is 1.6.1. The upstream 1.7.0 image moves to vLLM 0.33.0. Before changing the shared image, test worker argument parsing and measured startup context on each GPU. Include the A30 KV dtype and same-node L40S TP2 in that check. |
| [Muse production on two L40S](../../../values/production/muse-glimmer.yaml) | 1.7.0 validates parser selections more strictly and changes streaming Responses termination. Keep the proven parser pair and image. For a candidate image, check parser startup, streamed tool calls through Switchyard, and a typed terminal Responses event. Its success event is `response.completed`. Test vision and the advertised 131072-token context as well. |
| [Inkling on GB10](../../../values/production/inkling-2-mini.yaml) and [two L40S](../../../values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml) | These use different development builds of Dynamo 1.8.0. The GB10 image bundles SGLang and the L40S image uses vLLM. Compare the pinned adapter and engine for each build before adopting a stable-release default. Use the [runtime guide and capability checks](../../../runtime/inkling-2-mini/README.md). |

The intervening Dynamo 1.6.2 release keeps vLLM 0.31.0. The Muse parser patch
checks the Dynamo version and parser source hash as well. A 1.6.2 Muse candidate
would need those checks reviewed and its streamed tool handoff tested.
[1.6.2 release notes](https://github.com/ai-dynamo/dynamo/releases/tag/v1.6.2) ·
[Muse build checks](../../../runtime/muse-glimmer/patch_tool_handoff.py)

## NVIDIA single-Spark recipes reviewed on 2026-11-28

Compared the 12 source files in the lock at `7b2ee45` with NVIDIA's `bb51508`
(v0.69). Eleven changed titles, validation metadata, or notes. Their launch settings
matched. The new text-only guidance for Bolt, Super VL, Qwen3.8-27B and Flash Next
FP4-Local would disable image inputs. Preserve vision on their multimodal profiles.
The locked Qwen3.5-122B source path returned 404 and the current tree contained no
122B recipe. Keep its reproducible pin. Revisit when the collector reports a new
launch setting or NVIDIA publishes a matching replacement. [Source lock](../../../config/model-catalog/nvidia-spark.json)
· [Reviewed NVIDIA tree](https://github.com/NVIDIA/local-ai-inference-recipes/tree/bb515086841e7a81e7d51925561338e7dee35023)
· [Bolt recipe and text-only option](https://raw.githubusercontent.com/NVIDIA/local-ai-inference-recipes/bb515086841e7a81e7d51925561338e7dee35023/models/nvidia/nemotron-3.5-bolt-74b-a9b/dgx-spark/linux/vllm/128gb/iq2/recipe.yaml)

## Inkling named tool selection observed on 2026-11-24

The saved synthetic Chat Completions stream in
`artifacts/inkling-parallel-tools-20261124/forced-tool-selection.sse` contains
two distinct tool indices and finishes with `tool_calls`. The caller's named
selection gate expected one. On a recurrence, check the call count, request policy
and continuation separately before changing a parser or retrying the release.
The [GB10 validation notes](../../../runtime/inkling-2-mini/README.md#gb10-validation-on-daedalus)
give the single-call and parallel-call checks. Raw captures stay local.

## Local test baseline on 2026-11-28

All 120 recipes listed by `make models` and the private Muse maintenance bridge
passed Helm lint and render. The full suite ran 173 tests with 22 failures,
3 errors and 10 skips. The same 25 cases failed in a clean copy of revision
`f4c6890`, including retired model fixtures and the dashboard export. Compare
case names against the base revision when a future run fails.

## Deployment smoke check on 2026-11-28

During the November 1 Muse rollout, the pod became Ready before its frontend
registered the model. In a local replay, the documented LAN check passed when
another model was the only one listed. The deployment guide now requires the
selected recipe's model ID in discovery and sends the Responses request to that
ID. When changing discovery, replay both the missing-ID case and the case where
the selected model appears second. [Muse rollout evidence](../../../docs/investigations/muse-glimmer-vlm-2026-11-01.md) ·
[LAN check](../../../README.md#4-deploy-and-check-a-model) ·
[Regression tests](../../../tests/test_responses_smoke.py)
