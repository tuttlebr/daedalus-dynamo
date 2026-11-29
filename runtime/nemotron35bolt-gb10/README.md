# Nemotron 3.5 Bolt on GB10

The [current GB10 recipe](../../values/nvidia/nvidia-nemotron-3-5-bolt-74b-a9b-24gb/dgx-spark/tp1-pp1-dp1.yaml)
uses the NVIDIA Spark runtime and a pinned LiLiCorr DFlash draft. Its tuning
layer sets FP8 KV, 64-token prefix matching and automatic context sizing.
[Resolved settings source](../../values/nvidia/nvidia-nemotron-3-5-bolt-74b-a9b-24gb/dgx-spark/_tuning.yaml)

The October 2026 cache tests used a separate runtime. Its Dockerfile pins vLLM `0.32.0rc1.dev100+g77154ca61`, Dynamo
`1.6.1`, ModelExpress `0.7.0` and b12x `1.5.1`. The earlier deployment values
are kept as a [regression fixture](../../tests/fixtures/retired-values/nemotron35bolt-gb10.yaml).

## October 2026 cache measurements

The tested configuration disabled DFlash, kept prefix caching, and set
`--prefix-match-unit 16`, a 131,072-token context limit and a 48 GiB KV pool.
Removing the draft's sliding-window cache group allowed finer-grained reuse.
Without an explicit prefix-match unit the remaining groups would have used
block-sized prefix hashes.

On October 26 the non-speculative worker used six 4,224-token cache groups
with 16-token prefix matching. A five-turn replay reused 29,680 of 45,185 prompt
tokens (65.69%). Repeating a long prompt reused 8,752 of 8,756 tokens.
Both cold and warm calls retrieved the requested number, although open-ended
reasoning differed. The checks did not establish numerical equivalence or
measure hit rates on the full AIPerf workload.

## Stable Dynamo generation compatibility

The model still requires the pinned vLLM 0.32 development engine. Dynamo 1.6.1
imports an embedding helper whose old ZMQ API was removed in that engine.
[`patch_dynamo_generation_import.py`](./patch_dynamo_generation_import.py)
defers that unused import into the embedding function, allowing generation
startup without substituting an incompatible API. It checks both package
versions and the original source hash, which is unchanged in the published
1.6.1 wheel; the image build imports the complete
Dynamo vLLM entrypoint afterward. This image supports this Bolt generation
profile; its multiprocess embedding path is not supported.

The October 27 Dynamo upgrade retained those engine settings and passed chat
and Responses checks through the authenticated LAN gateway, including streamed
tools, strict empty-argument calls and tool-result continuations. The cache and
long-context measurements apply to the earlier build.

## Mamba prefill checkpoint correction

`patch_mamba_prefill_alignment.py` corrects the block size used by
`Scheduler._mamba_block_aligned_split`. The pinned runtime uses the minimum
cache-group block size (`cache_config.block_size`) in that method. DFlash adds
a 64-token group alongside Bolt's 4,496-token Mamba groups. Using 64 to decide
whether a Mamba checkpoint can be exported disagrees with the allocator and
exporter, which use 4,496. The scheduler can therefore skip a required prefill
split even though the exporter cannot produce the checkpoint internally.

The startup log with DFlash confirms ten 4,496-token groups and one 64-token group. These
resolve to a 17,984-token scheduler LCM and 16-token hash granularity. Those
values serve different purposes: the checkpoint's state-slot geometry must
use the Mamba block size. The patch changes that method to read
`cache_config.mamba_block_size`. The pinned model runner already uses the
correct Mamba size when restoring state; it needs no corresponding seed fix.

With `--long-prefill-token-threshold 1024` and a 9,034-token prompt, the
installed method never ends a chunk at its
9,008-token reusable checkpoint and incorrectly skips the split that would
make it available. The allocator's actual checkpoint predicate rejects export
from the final chunk. With the patch, the scheduler ends a chunk at 9,008 and
then processes the remaining 26 tokens, making that checkpoint available.

The October 26 investigation observed zero per-request cached tokens for all
15 diagnostic conversation requests, including preserved-reasoning and
non-thinking variants. A separate identical 8,758-token prompt replay also
reported zero cached tokens. These tests bypassed AIPerf and called the same
Dynamo frontend directly, isolating the failure below the benchmark client.

The Dockerfile applies the correction during image construction. The patch
requires the audited vLLM version and SHA-256 of the original scheduler source
and refuses unexpected upstream code. Rebuild under a new image tag before
selecting the new image in the serving profile. The October 26 deployment used
`1.6.0dev20261019-vllm77154ca-mamba-prefill-20261026-2`.

Run the CPU regression checks with:

```bash
python3 -m unittest discover -s tests -p 'test_bolt_mamba_prefill_alignment.py' -v
```

The fixture contains the installed scheduler method and checkpoint predicates
from the pinned vLLM revision. The tests reproduce missing checkpoints across
all five diagnostic prompt lengths before the correction, verify checkpoint
availability afterward, and preserve behavior when cache-group sizes agree.

These checks cover checkpoint scheduling with a compatible cache manager.
The previous DFlash configuration used `SlidingWindowManager`, which explicitly disables
fine-grained hits. That forced a 17,984-token reuse alignment, above the default
benchmark prompt lengths. Repeated requests after the scheduler-only deployment still yielded zero
cache hits. A regression test covers this sliding-window fallback. The subsequent non-speculative deployment passed the functional cache checks. Do not assume the modeled
70.23% equals the eventual full-run hit ratio:
chat serialization, block granularity, retained states, and concurrent traffic
still affect it. Changing reasoning settings or the workload would obscure whether the fix improves reuse.

The original investigation files were kept under the operator’s local
`artifacts/kv-cache-review-20261026/investigation/` directory.
