"""Check the installed worker's expert tables on CPU against GGUF decoding."""

import argparse
from pathlib import Path

import gguf
import torch

from vllm.models.inkling2.nvidia.inkling_gguf import _expert
from vllm.models.inkling2.nvidia.inkling_gguf_moe import _unpack


def check_expert(tensor, layer, rank, projection):
    # Sample one different expert per layer from each contiguous TP2 shard.
    index = rank * 64 + layer
    raw = tensor.data[index:index + 1]
    packed = _expert(tensor._replace(data=raw), layer, projection)
    codes, scale, minimum = _unpack(packed, projection == "w2" and layer < 6)
    decoded = codes.float().unflatten(-1, (-1, 32)) * scale.float().unsqueeze(-1)
    if minimum is not None:
        decoded += minimum.float().unsqueeze(-1)
    actual = decoded.flatten(-2).bfloat16()
    reference = torch.from_numpy(gguf.dequantize(raw, tensor.tensor_type)).bfloat16()
    if projection == "w13":
        # Check gate and up independently against their original row ranges.
        gate, up = reference.chunk(2, dim=1)
        matches = torch.equal(actual[:, 0::2], gate) and torch.equal(actual[:, 1::2], up)
    else:
        matches = torch.equal(actual, reference)
    if not matches:
        raise ValueError(f"{tensor.name} expert {index} differs from the GGUF reference")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    reader = gguf.GGUFReader(args.checkpoint, mode="c")
    tensors = {t.name: t for t in reader.tensors}
    for layer in range(24):
        for rank in range(2):
            for projection, label in (("w13", "gate_up"), ("w2", "down")):
                tensor = tensors[f"blk.{layer}.ffn_{label}_exps.weight"]
                check_expert(tensor, layer, rank, projection)
    print("96 expert projections matched the GGUF reference at BF16 precision.")


if __name__ == "__main__":
    main()
