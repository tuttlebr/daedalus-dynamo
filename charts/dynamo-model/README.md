# Dynamo model chart

`model.deploymentMode` selects the resource to render. `direct` creates a
`DynamoGraphDeployment` using the `nvidia.com/v1alpha1` services schema.
`dgdr` creates a `nvidia.com/v1beta1` `DynamoGraphDeploymentRequest` with a
`v1alpha1` graph override for the planner. The chart also renders the configured
cache PVC, Redis and availability resources. Moving the graph itself to
`v1beta1` requires migrating its services to components and pod templates.

Use `make render <recipe.yaml>` for layered catalog entries. Raw `helm -f` does
not resolve `extends`; first run `scripts/model_values.py resolve`. The chart's
`values.yaml` and `values.schema.json` define the final resolved contract.

## Shared Model Express startup

Install `charts/dynamo-model-runtime` once per namespace (`make runtime-install`).
It owns one immutable ConfigMap, `dynamo-modelexpress-runtime-v1`, containing
`server.sh` and `wait-cache.sh`. Model releases reference it with
`modelexpress.runtimeConfigMap` and do not own or delete it.

Each ModelExpress pod passes model ID, pinned revision, cache location, Redis
endpoint and download policy as environment variables. Its worker mounts the
same scripts and waits for that exact revision's completion marker. A failed
download cannot publish an older snapshot. Each recipe has its own cache PVC and Redis service.

The script contract uses ordinary pod volumes, mounts and environment variables.
To use the scripts in a hand-authored DGD or a future API’s pod template,
mount them explicitly. Install the ConfigMap once in each namespace that uses it. Version the name when changing
an immutable script contract, and migrate consumers deliberately.

An empty `modelexpress.runtimeConfigMap` retains the historical inline startup
path for regression fixtures and external existing callers. Catalog recipes all
use the shared ConfigMap. `worker.vllmOptions` provides mergeable named flags:
true emits a flag, false/null omits it, scalar values become quoted argv, and
mapping values become quoted JSON. `worker.vllmArgs` remains available for literal
shell argv fragments, including the served-model environment variable. Set
`worker.useModelCacheSnapshot` to load vLLM from the exact local snapshot after
the ModelExpress runtime signals that the pinned revision is ready.

On the Inkling L40S recipe, `worker.inklingGguf` selects the pinned text
checkpoint. The worker checks its digest and loads the GGUF using the
[Inkling loader](../../runtime/inkling-2-mini/README.md#gguf-text-weights-on-l40s).
`model.id` remains the client ID and the source of the supporting files.
The GGUF loader requires the pinned support snapshot and excludes LoRA.

For other direct vLLM deployments, `worker.loraAdapter` adds a second model ID on
the same worker. The chart sets the worker's `modelRef` to the base ID,
enables LoRA at the configured rank and creates a `DynamoModel`. Its
`file://` source points to the selected subfolder on the model cache volume.
The worker image needs `hf` and `sha256sum`. Startup checks both files and
uses the pinned Hub revision if either digest fails. A failed download or a
second digest mismatch stops startup. Manage the adapter’s gateway route
separately from the base route.

The optional `worker.inklingKernelProfile` selects
[L40S TP2 attention and expert kernels](../../runtime/inkling-2-mini/README.md#l40s-attention-and-experts)
for compatible Inkling weights. The worker checks the pinned vLLM sources and the
patched files before installing them in its writable layer. A different
build keeps its bundled kernels. Leave the field unset to disable this profile.

The separate `worker.loraAdapter.kernelProfile` selects the
[Inkling L40S TP2 tuning](../../runtime/inkling-2-mini/README.md#l40s-lora-kernels).
The chart mounts a read-only ConfigMap on the worker and sets
`VLLM_TUNED_CONFIG_FOLDER`. The ConfigMap name includes a digest of the tables
so edits replace the worker. The pinned worker also uses `patch` to enable
direct BF16 accumulation. Leave this field unset for standard LoRA kernels.

Direct SGLang graphs launch `python3 -m dynamo.sglang`. Each entry in
`worker.sglangArgs` supplies one literal argument. The frontend and worker can
mount the same runtime files through `model.sharedVolumes` and
`model.sharedVolumeMounts`. The [Inkling recipe](../../runtime/inkling-2-mini/README.md)
uses those fields for the compact GB10 image.

## Deployment scope

Catalog recipes use one worker, PP1/DP1 and local multiprocessing. L40S TP2
requests two GPUs in one pod. Spark and A30 use TP1. Model revisions are pinned
both in Model Express and vLLM. Planner autoscaling is disabled for these fixed
single-node recipes. The generic chart retains its existing Planner and TRT-LLM
options for callers that explicitly select them.

PVCs carry `helm.sh/resource-policy: keep` and survive model release uninstall.
The shared runtime release is independent of model release lifecycle. See the
[recipe guide](../../docs/model-recipes.md) for the hardware inventory, fit
assumptions, complete coverage and validation evidence.
