# Qwen3.6 FP8 on one L40S

This directory contains the cache and frontend adapters for an earlier
same-release staging trial. The FP8 values now live in the regression fixtures.
Use `make models` in the Dynamo checkout to select a deployable recipe.
[Retired values](../../tests/fixtures/retired-values/staging/qwen36-35b-fp8-l40s.yaml) · [Recipe guide](../../docs/model-recipes.md)

## Cache and runtime

The trial used one L40S on `daedalus-03` and kept the
`qwen38-27b-vllm-l40s-frontend` Service. The post-renderer configures the official
`Qwen/Qwen3.6-35B-A3B-FP8` checkpoint with the previous
`Qwen/Qwen3.8-27B-FP8` name as a compatibility alias. The two names select the
same weights. The frontend and worker load the pinned snapshot offline.
ModelExpress keeps its original claim. [Model pin](model-pin.json) · [Post-renderer](../../scripts/qwen36_fp8_postrender.py)

Cache preparation verifies the pinned files and weight shards before writing
its completion marker to a separate retained claim. On startup the frontend
and worker check that marker, the six metadata hashes, the shard sizes and
the paths within the cache. Preparing a cache is a separate data operation.
[Cache preparation and verification](CACHE.md)

The fixture specifies FP8 weights, BF16 KV, TP1, three sequence slots, a
4,096-token batch budget and a 131,072-token context limit. One full-length
request needs about 2.5 GiB of attention KV before recurrent state and alignment.
The 4 GiB pool can therefore queue or evict requests long before three
full-length contexts fit. Qualifying a new recipe requires measuring usable
capacity after graph capture and checking tools on the actual frontend.

The staging file selects the safetensors loader, Triton MoE, chunked prefill and
prefix caching. The frontend requests 4 GiB and has an 8 GiB limit. The trial
chose BF16 KV because the checkpoint lacked calibrated FP8 KV scales. Its
hybrid attention and recurrent-state page alignment also ruled out a
1,024-token batch budget. The local snapshot supplies both weights and tokenizer.
Verify the cache again after changing its files.

## Local regression checks

From the Dynamo root, inspect the archived input to the adapter.

```bash
helm template qwen38-27b-l40s charts/dynamo-model \
  --namespace daedalus-dynamo \
  -f tests/fixtures/retired-values/staging/qwen36-35b-fp8-l40s.yaml
```

The archived values pin Dynamo 1.6.0. The current frontend framing adapter
requires a specific 1.6.1 image digest and rejects the archived render. The
[launcher](frontend_tool_framing.py) checks XGrammar 0.2.7 and the source hash
before accepting Qwen's empty-call closing tag for strict empty-object schemas.
It also accepts the original blank-line form. A frontend ConfigMap supplies the
wrapper. A launcher-only change can be checked against the saved worker UID,
without scheduling another GPU or reloading the weights.

The October 27 trial passed automatic, required and named empty-argument calls,
streaming calls and tool-result round trips through Chat and Responses. The
record includes the non-node LAN gateway check. Read the original report from
the Dynamo checkout with `git show d8fba45:docs/stack-upgrade-20261027.md`.

For a future same-release transition, save the active values, manifests, model
aliases and claim identities before draining the occupied GPU. Use the saved
Helm revision for rollback and retain both cache claims. Verify the existing
frontend address, each advertised alias, tool calls and their continuations
before directing clients to the new worker.
