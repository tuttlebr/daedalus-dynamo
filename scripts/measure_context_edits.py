#!/usr/bin/env python3
"""Measure prefix-only prefill and candidate suffix reuse in synthetic token traces."""

import argparse
import copy
import json
import sys
from pathlib import Path


def common_prefix(left, right):
    for i, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return i
    return min(len(left), len(right))


def longest_cached_run(previous, candidates):
    """Longest contiguous candidate in the previous input, regardless of position."""
    if not candidates or not previous:
        return 0
    # A suffix automaton indexes every substring in linear space. Repeated
    # document text and long system prefixes are common in these traces.
    edges, parent, length, last = [{}], [-1], [0], 0
    for token in previous:
        current = len(edges)
        edges.append({})
        parent.append(0)
        length.append(length[last] + 1)
        p = last
        while p >= 0 and token not in edges[p]:
            edges[p][token] = current
            p = parent[p]
        if p >= 0:
            child = edges[p][token]
            if length[p] + 1 == length[child]:
                parent[current] = child
            else:
                clone = len(edges)
                edges.append(edges[child].copy())
                parent.append(parent[child])
                length.append(length[p] + 1)
                while p >= 0 and edges[p].get(token) == child:
                    edges[p][token] = clone
                    p = parent[p]
                parent[child] = parent[current] = clone
        last = current
    node = matched = best = 0
    for token in candidates:
        while node and token not in edges[node]:
            node = parent[node]
            matched = length[node]
        if token in edges[node]:
            node = edges[node][token]
            matched += 1
            best = max(best, matched)
        else:
            matched = 0
    return best


def measure(previous, before_edit, after_edit):
    """Previous is the cached input in this scope, or [] for a cold request."""
    prefix = common_prefix(previous, after_edit)
    split = common_prefix(before_edit, after_edit)
    suffix = 0
    if before_edit != after_edit:
        limit = min(len(before_edit), len(after_edit)) - split
        while suffix < limit and before_edit[-suffix - 1] == after_edit[-suffix - 1]:
            suffix += 1
    # Count only the part of this suffix actually present at the same offset
    # in the previous unedited prefix. Exclude the normal cache hit and newly
    # appended calls/results that the worker has never processed.
    old_start = len(before_edit) - suffix
    new_start = len(after_edit) - suffix
    known_end = min(suffix, max(0, common_prefix(previous, before_edit) - old_start))
    already_hit = max(0, prefix - new_start)
    return {
        "edited": before_edit != after_edit,
        "first_changed_token": split if before_edit != after_edit else None,
        "input_tokens": len(after_edit),
        "prefix_tokens": prefix,
        "prefix_only_prefill_tokens": len(after_edit) - prefix,
        "unchanged_suffix_tokens": suffix,
        "eligible_suffix_tokens": max(0, known_end - already_hit),
        "contiguous_ceiling_tokens": longest_cached_run(
            previous, after_edit[max(prefix, new_start) :]
        ),
    }


def chat_renderer(directory):
    """Render with the checkpoint's local tokenizer and the serving template kwargs."""
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)

    def render(body):
        if body is None:
            return []
        messages = copy.deepcopy(body["messages"])
        for message in messages:
            for call in message.get("tool_calls") or []:
                fn = call["function"]
                if isinstance(fn.get("arguments"), str):
                    fn["arguments"] = json.loads(fn["arguments"])
        return tokenizer.apply_chat_template(
            messages,
            tools=body.get("tools") or None,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=False,
            **body.get("chat_template_kwargs", {}),
        )

    return render


def report(lines, render=None):
    rows = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        event = json.loads(line)
        fields = [event[key] for key in ("previous", "before_edit", "after_edit")]
        if render is not None:
            fields = [render(body) for body in fields]
        if any(
            not isinstance(seq, list) or any(type(t) is not int or t < 0 for t in seq)
            for seq in fields
        ):
            raise ValueError(f"line {number} requires arrays of nonnegative token IDs")
        rows.append({"case": event["case"], **measure(*fields)})
    prefill = sum(row["prefix_only_prefill_tokens"] for row in rows)
    eligible = sum(row["eligible_suffix_tokens"] for row in rows)
    ceiling = sum(row["contiguous_ceiling_tokens"] for row in rows)
    return {
        "requests": len(rows),
        "edits": sum(row["edited"] for row in rows),
        "prefix_only_prefill_tokens": prefill,
        "eligible_suffix_tokens": eligible,
        "eligible_share": eligible / prefill if prefill else None,
        "contiguous_ceiling_tokens": ceiling,
        "ceiling_share": ceiling / prefill if prefill else None,
        "rounds": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "trace",
        type=argparse.FileType("r"),
        default=sys.stdin,
        nargs="?",
        help="JSONL with case, previous, before_edit and after_edit",
    )
    parser.add_argument(
        "--tokenizer",
        type=Path,
        help="Local checkpoint for Chat payloads (null previous starts a cold scope)",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            report(
                args.trace, chat_renderer(args.tokenizer) if args.tokenizer else None
            ),
            indent=2,
        )
    )
