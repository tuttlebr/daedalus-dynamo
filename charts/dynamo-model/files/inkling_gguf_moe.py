"""L40S TP2 expert projections for the Inkling-2-Loop IQ4_NL GGUF.

Keep the original block scales and Q5_1 minima in FP16. Expand only the
integer codes at startup. The two matrix products use Inkling's existing
routing, row alignment, SiTU activation, combination and TP reduction.
"""

import torch
from torch import nn

from vllm.distributed import get_tensor_model_parallel_rank, get_tensor_model_parallel_world_size
from vllm.triton_utils import tl, triton

from .moe import Inkling2Experts
from .ops.moe_sm90 import HummingExperts


def _unpack(raw, q5):
    # Each block stores the low nibbles of the first 16 columns and the
    # high nibbles of the next 16 together. Q5_1 has a separate high bit.
    blocks = raw.unflatten(-1, (-1, 24 if q5 else 18))
    scales = blocks[..., :2].view(torch.float16).squeeze(-1).contiguous()
    minima = blocks[..., 2:4].view(torch.float16).squeeze(-1).contiguous() if q5 else None
    codes = torch.empty((*scales.shape, 32), device=raw.device, dtype=torch.int8)
    table = torch.tensor(
        [-127, -104, -83, -65, -49, -35, -22, -10, 1, 13, 25, 38, 53, 69, 89, 113],
        dtype=torch.int8, device=raw.device,
    )
    shifts = torch.arange(8, dtype=torch.uint8, device=raw.device)
    # Bound scratch space independently of the number of experts.
    for part, out in zip(blocks.split(4), codes.split(4)):
        packed = part[..., -16:]
        idx = torch.cat((packed & 15, packed >> 4), dim=-1)
        if q5:
            high = (part[..., 4:8, None] >> shifts).flatten(-2) & 1
            out.copy_(idx | (high << 4))
        else:
            out.copy_(torch.index_select(table, 0, idx.flatten().int()).view_as(idx))
    return codes.flatten(-2), scales, minima


@triton.jit
def _project(
    X, Codes, Scale, Minimum, Y, Rows, Experts, Count, num_rows,
    TOPK: tl.constexpr, N: tl.constexpr, K: tl.constexpr,
    BM: tl.constexpr, BN: tl.constexpr, BK: tl.constexpr,
):
    block = tl.program_id(0)
    if block * BM >= tl.load(Count):
        return
    expert = tl.load(Experts + block)
    if expert < 0:
        return
    rows = tl.load(Rows + block * BM + tl.arange(0, BM))
    valid = (rows >= 0) & (rows < num_rows)
    cols = tl.program_id(1) * BN + tl.arange(0, BN)
    weights = expert * N + cols
    acc = tl.full((BM, BN), 0.0, tl.float32)
    for start in range(0, K, BK):
        k = start + tl.arange(0, BK)
        inputs = tl.load(X + (rows[:, None] // TOPK) * K + k[None, :], mask=valid[:, None], other=0)
        indices = weights[:, None] * (K // 32) + start // 32 + tl.arange(0, BK // 32)[None, :]
        scale = tl.load(Scale + indices).to(tl.float32)
        code = tl.load(Codes + weights[:, None] * K + k[None, :])
        values = tl.reshape(code, (BN, BK // 32, 32)).to(tl.float32) * scale[:, :, None]
        if Minimum is not None:
            values += tl.load(Minimum + indices).to(tl.float32)[:, :, None]
        w = tl.reshape(values, (BN, BK)).to(tl.bfloat16)
        acc = tl.dot(inputs, tl.trans(w), acc)
    tl.store(Y + rows[:, None] * N + cols[None, :], acc, mask=valid[:, None])


class _Projections(HummingExperts):
    """Reuse the existing gather, activation and scatter around each product."""

    def __init__(self, gate_up, down, q5):
        self.num_experts = gate_up.size(0)
        self._l40s = True
        self.tables = {"w13": _unpack(gate_up, False), "w2": _unpack(down, q5)}

    def _block_m(self, name, rows):
        return 16 if rows <= 1024 else 32 if rows <= 4096 else 64

    def _gemm(self, name, inputs, rows, alignment, top_k, valid_rows):
        sorted_ids, expert_ids, count = alignment
        codes, scales, minima = self.tables[name]
        _, n, k = codes.shape
        block_m = self._block_m(name, valid_rows)
        block_n = 64 if block_m == 16 else 128
        out = inputs.new_empty((rows, n))
        grid = (triton.cdiv(sorted_ids.numel(), block_m), n // block_n)
        _project[grid](
            inputs, codes, scales, minima, out, sorted_ids, expert_ids, count, rows,
            top_k, n, k, block_m, block_n, 64, num_warps=4, num_stages=3,
        )
        return out


class GGUFExperts(Inkling2Experts):
    def __init__(self, config, first_visit):
        nn.Module.__init__(self)
        self.ep_rank = get_tensor_model_parallel_rank()
        self.ep_size = get_tensor_model_parallel_world_size()
        if (self.ep_size, config.n_routed_experts, config.num_experts_per_tok,
                config.hidden_size, config.intermediate_size) != (2, 128, 8, 2304, 1152):
            raise ValueError("Inkling GGUF requires the Mini TP2 expert layout")
        self.num_experts = 64
        self.topk = config.num_experts_per_tok
        self.gate_cap = config.mlp_gate_softcap
        self.up_cap = config.mlp_up_softcap
        self.sm100 = self.sm120 = False
        self.q5 = first_visit < 6
        self._register("w13_weight", (2304, 72 * 18), torch.uint8)
        self._register("w2_weight", (2304, 36 * (24 if self.q5 else 18)), torch.uint8)
        start = self.ep_rank * self.num_experts
        self.register_buffer(
            "expert_bounds", torch.tensor([start, start + self.num_experts], dtype=torch.int32),
            persistent=False,
        )
        self.humming = None

    def process_weights_after_loading(self):
        self.humming = _Projections(self.w13_weight.data, self.w2_weight.data, self.q5)
        for param in (self.w13_weight, self.w2_weight):
            param.data = param.data.new_empty((0,))
