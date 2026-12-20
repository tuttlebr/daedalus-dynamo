---
name: daedalus-dynamo-maintainer
description: Diagnose Daedalus Dynamo runs, check NVIDIA recipe changes and maintain model values, deployment commands and docs.
---

# Maintain Daedalus Dynamo

Read [project rules](../../AGENTS.md), [review decisions](references/review-notes.md)
and the working diff. From the root run
`python3 skills/daedalus-dynamo-maintainer/scripts/review_inputs.py`.
Optionally pass a log or run directory. Use `--offline` for local work.

1. The [collector](scripts/review_inputs.py) sorts by mtime and scans the last
   128 KiB. Verify original run time, image, release, component and first
   failure against a retry, reproduction or [investigation](../../docs/investigations).
   Match AIPerf lengths, concurrency, output budget, context and cache before
   comparing errors, first-token and inter-token latency.
2. For incidents pin context and namespace. Check events, pods and bounded
   frontend, worker or ModelExpress logs (`--since=1h --tail=200`, add
   `--previous` after restart). Trace discovery through gateway to consumer.
   Keep credentials, prompts, bodies, backups and raw logs private.
3. Find the actual overlay with `make models`, including selected maintenance
   bridges. Run `python3 scripts/model_values.py get "$recipe" recipe` and
   `python3 scripts/model_values.py resolve "$recipe"`. Compare checkpoint,
   quantization, backend build, CRD and platform versions, hardware, mode,
   TP/PP/DP, context/KV policy, parsers and modalities. GB10 shares memory.
   L40S TP2 needs two colocated GPUs. Check A30 kernel and KV limits.
4. For upstream reviews compare [releases](https://github.com/ai-dynamo/dynamo/releases),
   [docs](https://docs.nvidia.com/dynamo/), tagged recipes, engine source and
   [Spark lock](../../config/model-catalog/nvidia-spark.json) at pinned and
   candidate revisions. Verify renamed sources, capacity and launch flags.
   Record URL, revision, affected paths and test. If API lookup fails, try
   official pages and flag unresolved freshness.
5. Fix the owning layer and guide. Follow [regeneration rules](../../docs/model-recipes.md)
   for generated tuning files versus hand-written or production overrides.
   Replay generation in a disposable copy. Check links, commands, relevant
   tests and `make check-recipe "$recipe"`. For upgrade help compare
   `make -n upgrade "$recipe" KUBECTL=false` on routed and private recipes.
   For shared edits [enumerate](../../scripts/model_values.py) all affected
   variants, including private recipes, and compare renders with a control.

Maintenance covers local edits. Before authorized rollout inventory clients,
back up Helm values, revision and routes and plan rollback. Preserve HTTP
32360, TLS 32359, internal 8000, bearer auth, aliases and storage. Require
explicit approval for breaks. [Verify](../../README.md#4-deploy-and-check-a-model)
discovery and requests from a non-node LAN client and affected consumer
before and after. Roll back regressions.

Report evidence, changes, tests and pending hardware or client checks.
For repeatable gaps, revise the smallest rule, collector check or test.
Replay failing and working cases. Replace stale review notes with evidence,
scope, decision and revisit condition. Skip edits without new evidence.
