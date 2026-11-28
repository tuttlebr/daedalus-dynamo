# Dense Qwen3.8 regression profile on one L40S

The archived staging overlay describes `Qwen/Qwen3.8-27B-FP8` at revision
`017b9c7af6b5689d5dd426a76e0bc077eb5ca20a`. It used the
`qwen38-27b-vllm-l40s` graph, one L40S, a 131,072-token limit, four sequence
slots, a 4,096-token batch budget and a 9 GiB BF16 KV pool. It kept the vision
encoder enabled and disabled speculation, MTP, Planner and scaling. Both roles
allowed 120 seconds for health requests during long prefills.

The trial chose BF16 KV because the FP8 checkpoint lacked calibrated KV-scale
tensors. The startup gate called for at least 131,072 usable tokens. Measuring
four concurrent requests at that length required a separate capacity check on
`daedalus-03`.

The post-renderer loads the retained snapshot offline and keeps ModelExpress
on its original cache. Its startup check
compares six metadata hashes and the indexed shard sizes with the model pin.
A shard size match checks completeness only. The frontend also uses the shared
empty-argument tool framing adapter. [Model pin](model-pin.json) · [Post-renderer](../../scripts/qwen38_dense_postrender.py)

To inspect the inputs to the regression tests, render the base and overlay
together from the Dynamo root.

```bash
helm template qwen38-27b-l40s charts/dynamo-model -n daedalus-dynamo \
  -f tests/fixtures/retired-values/qwen38-27b-l40s.yaml \
  -f tests/fixtures/retired-values/staging/qwen38-27b-bf16kv-l40s.yaml
```

The frozen values render a 1.6.0 frontend. The shared framing adapter requires
a specific 1.6.1 image and rejects that render. Use `make models` to find a
supported deployment input. For rollback of an existing release, restore the
operator's saved revision and verify its frontend, served model and worker
count. Keep its cache claims. [Retired profiles](../../tests/fixtures/retired-values/README.md)
