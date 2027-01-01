"""Read the pinned Inkling-2-Loop GGUF in the vLLM worker's tensor layout.

The GGUF contains the entire text backbone. The separate HF snapshot supplies
the image encoder, tokenizer, processor, architecture and DSpark draft only.
"""

import os
from pathlib import Path

import gguf
import torch
from safetensors import safe_open


_ROOT = {
    "embed.weight": "token_embd",
    "embed_norm.weight": "token_embd_norm",
    "unembed.weight": "output",
    "norm.weight": "output_norm",
    "attn_res.output_query": "output_res_query",
}
_LAYER = {
    "attn.wq_du.weight": "attn_q",
    "attn.wk_dv.weight": "attn_k",
    "attn.wv_dv.weight": "attn_v",
    "attn.wr_du.weight": "attn_rel",
    "attn.wo_ud.weight": "attn_output",
    "attn.gate_attn.weight": "attn_gate",
    "attn.attn_sink_proj.weight": "attn_sink_proj",
    "attn.q_l2_clip.scale": "attn_q_clip",
    "attn.rel_l2_clip.scale": "attn_rel_clip",
    "attn.rel_logits_proj.proj": "attn_rel_bias",
    "attn.k_sconv.weight": "attn_k_conv",
    "attn.v_sconv.weight": "attn_v_conv",
    "attn.k_sconv.static_w": "attn_k_conv",
    "attn.v_sconv.static_w": "attn_v_conv",
    "attn.k_sconv.weight_proj": "attn_k_conv_proj",
    "attn.v_sconv.weight_proj": "attn_v_conv_proj",
    "attn_norm.weight": "attn_norm",
    "q_input_norm.weight": "attn_q_inp_norm",
    "k_input_norm.weight": "attn_k_inp_norm",
    "v_input_norm.weight": "attn_v_inp_norm",
    "attn_sconv.weight": "attn_post_conv",
    "mlp_sconv.weight": "ffn_post_conv",
    "mlp.gate.weight": "ffn_gate_inp",
    "mlp_norm.weight": "ffn_norm",
}
for _name, _kind in (("attn", "q"), ("k", "k"), ("v", "v"), ("mlp", "ffn")):
    for _op in ("down", "gain", "forget"):
        _LAYER[f"controllers.{_name}.{_op}_weight"] = f"loop_{_kind}_ctrl_{_op}"


def _name(key):
    if key in _ROOT:
        return _ROOT[key] + ".weight"
    group, number, suffix = key.split(".", 2)
    if group == "attn_res":
        # An attention query mixes inputs for the following layer.
        layer = int(suffix)
        if number == "attn_queries":
            return f"blk.{layer + 1}.attn_res_query.weight"
        if number == "mlp_queries":
            return f"blk.{layer}.ffn_res_query.weight"
    if group != "layers":
        raise ValueError(f"Unknown Inkling tensor {key}")
    if suffix == "mlp.gate.bias":
        return f"blk.{number}.exp_probs_b.bias"
    return f"blk.{number}.{_LAYER[suffix]}.weight"


def _dense(tensor, dtype):
    if tensor.tensor_type == gguf.GGMLQuantizationType.F32:
        return torch.from_numpy(tensor.data).to(dtype)
    # Bound the temporary float32 copy of the embedding and output matrices.
    shape = tuple(int(d) for d in reversed(tensor.shape))
    result = torch.empty(shape, dtype=dtype, device="cpu")
    for start in range(0, shape[0], 2048):
        rows = slice(start, start + 2048)
        decoded = gguf.dequantize(tensor.data[rows], tensor.tensor_type)
        result[rows].copy_(torch.from_numpy(decoded))
    return result


def _expert(tensor, layer, projection):
    # Do not round the expert tables to a second low-precision format.
    kind = "Q5_1" if projection == "w2" and layer < 6 else "IQ4_NL"
    if tensor.tensor_type.name != kind:
        raise ValueError(f"Expected {kind} for {tensor.name}")
    raw = torch.from_numpy(tensor.data)
    if projection == "w13":
        # GGUF concatenates gate and up. Inkling SiTU consumes alternating rows.
        return raw.unflatten(1, (2, 1152)).transpose(1, 2).flatten(1, 2)
    return raw


def gguf_weights():
    path = Path(os.environ["INKLING_GGUF_FILE"])
    snapshot = Path(os.environ["INKLING_SUPPORT_SNAPSHOT"])
    reader = gguf.GGUFReader(path, mode="c")
    if reader.fields["general.architecture"].contents() != "inkling2_loop":
        raise ValueError("Expected Inkling-2-Loop GGUF")
    tensors = {t.name: t for t in reader.tensors}
    if len(tensors) != 704 or len(reader.tensors) != len(tensors):
        raise ValueError("Unexpected Inkling GGUF tensor inventory")

    # GGUF stores each layer's four messages in Q, K, V, MLP order.
    messages = torch.stack([
        torch.from_numpy(tensors.pop(f"blk.{i}.loop_msg_query.weight").data)
        for i in range(6, 18)
    ])
    queries = {
        "middle_cycle_cross_pass_queries": messages[:, [0, 3]].flatten(0, 1),
        "middle_cycle_cross_pass_kv_queries": messages[:, 1:3].flatten(0, 1),
    }
    with safe_open(snapshot / "model-00001-of-00001.safetensors", framework="pt", device="cpu") as support:
        for name in support.keys():
            if name.startswith("model.visual."):
                yield name, support.get_tensor(name)
                continue
            # Use header shapes and types only. Never read the base text weights.
            key = name.removeprefix("model.llm.")
            if ".mlp.experts." in key:
                continue
            spec = support.get_slice(name)
            dtype = {"F32": torch.float32, "BF16": torch.bfloat16}[spec.get_dtype()]
            if key in queries:
                value = queries.pop(key)
            else:
                value = _dense(tensors.pop(_name(key)), dtype)
                if key.endswith(".static_w"):
                    value = value.T.flip(0)
                elif key.endswith(".rel_logits_proj.proj"):
                    value = value.T
                elif key.endswith("sconv.weight"):
                    value = value.unsqueeze(1)
            if list(value.shape) != spec.get_shape() or value.dtype != dtype:
                raise ValueError(f"Incompatible Inkling tensor {name}")
            yield name, value.contiguous()

    for layer in range(24):
        for projection, label in (("w13", "gate_up"), ("w2", "down")):
            tensor = tensors.pop(f"blk.{layer}.ffn_{label}_exps.weight")
            name = f"model.llm.layers.{layer}.mlp.experts.{projection}_weight"
            yield name, _expert(tensor, layer, projection)
    if tensors or queries:
        raise ValueError("Unconsumed Inkling GGUF tensors")
    print(f"Loaded all {len(reader.tensors)} Inkling GGUF tensors from {path.name}", flush=True)
