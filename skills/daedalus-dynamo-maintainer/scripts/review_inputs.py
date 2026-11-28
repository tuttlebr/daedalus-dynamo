#!/usr/bin/env python3
"""Index local deployment evidence and check the upstream sources used by this project."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml


ROOT = Path(__file__).resolve().parents[3]
SPARK_REPO = "NVIDIA/local-ai-inference-recipes"
TAIL_BYTES = 128 * 1024
EVIDENCE_SUFFIXES = (
    ".log", ".stderr", ".err", ".jsonl", ".sse", "summary.json", "summary.md",
    "report.md", "events.json", "profile_export_aiperf.json",
)
MARKERS = {
    "gpu memory": rb"OOMKilled|OutOfMemoryError|CUDA out of memory|no available memory for the cache blocks",
    "pod startup": rb"FailedScheduling|SchedulingGated|UnexpectedAdmissionError|CrashLoopBackOff|ImagePullBackOff",
    "volume": rb"FailedMount|FailedAttachVolume|Multi-Attach error",
    "gateway": rb"EMFILE|too many open files|HTTP[/\d. ]+(?:502|503|504)\b",
    "tool selection": rb"tool_not_selected|forced_tool_selection",
    "test failure": rb"^(?:FAIL:|ERROR: test_|FAILED \()",
}


def evidence_paths(roots: Iterable[Path]) -> Iterator[Path]:
    for root in roots:
        if root.is_file():
            yield root
            continue
        for directory, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if not name.startswith(".")]
            for name in files:
                if name.endswith(EVIDENCE_SUFFIXES):
                    path = Path(directory) / name
                    if not path.is_symlink():
                        yield path


def recent_evidence(roots: Iterable[Path], limit: int) -> dict:
    files = {}
    for path in evidence_paths(roots):
        try:
            info = path.stat()
        except FileNotFoundError:
            continue  # A rotating log disappeared during discovery.
        if stat.S_ISREG(info.st_mode):
            files[path.absolute()] = info

    recent = []
    newest_first = sorted(files.items(), key=lambda item: (-item[1].st_mtime_ns, item[0]))
    for path, info in newest_first[:limit]:
        item = {
            "path": os.path.relpath(path, ROOT),
            "modified_utc": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(timespec="seconds"),
        }
        try:
            with path.open("rb") as stream:
                length = stream.seek(0, os.SEEK_END)
                stream.seek(max(0, length - TAIL_BYTES))
                tail = stream.read(TAIL_BYTES)
            item["tail_markers"] = [
                label for label, pattern in MARKERS.items() if re.search(pattern, tail, re.I | re.M)
            ]
        except OSError as exc:
            item["read_error"] = exc.strerror
        recent.append(item)
    return {"matching_files": len(files), "recent": recent}


def fetch(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "daedalus-dynamo-maintainer"})
    with urlopen(request, timeout=8) as response:
        return response.read()


def latest_dynamo() -> dict:
    try:
        release = json.loads(fetch("https://api.github.com/repos/ai-dynamo/dynamo/releases/latest"))
        if release["draft"] or release["prerelease"]:
            raise ValueError("expected a published stable release")
        return {
            "status": "checked",
            "tag": release["tag_name"],
            "published": release["published_at"],
            "release_notes": release["html_url"],
        }
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
        return {"status": "unavailable", "detail": str(exc)}


def compare_spark(profile: dict, head: str) -> dict:
    source = profile["source"]
    result = {"recipe": profile["values"], "source_path": source["path"], "pinned_commit": source["commit"]}
    if source["repository"].rstrip("/") != f"https://github.com/{SPARK_REPO}":
        return {**result, "status": "unavailable", "detail": "source repository differs from the reviewed catalog"}
    raw_url = f"https://raw.githubusercontent.com/{SPARK_REPO}"
    path = quote(source["path"])
    try:
        current = fetch(f"{raw_url}/{head}/{path}")
    except HTTPError as exc:
        status = "path missing" if exc.code == 404 else "unavailable"
        return {**result, "status": status, "detail": str(exc)}
    except (OSError, HTTPException) as exc:
        return {**result, "status": "unavailable", "detail": str(exc)}
    if hashlib.sha256(current).hexdigest() == source["sha256"]:
        return {**result, "status": "matches lock"}

    try:
        pinned = fetch(f"{raw_url}/{source['commit']}/{path}")
        if hashlib.sha256(pinned).hexdigest() != source["sha256"]:
            raise ValueError("pinned source does not match the local SHA-256")
        before, after = yaml.safe_load(pinned), yaml.safe_load(current)
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise ValueError("expected recipe mappings")
        changed = before.keys() ^ after.keys()
        changed.update(key for key in before.keys() & after.keys() if before[key] != after[key])
    except (OSError, HTTPException, ValueError, yaml.YAMLError) as exc:
        return {**result, "status": "unavailable", "detail": str(exc)}
    return {**result, "status": "content changed", "changed_fields": sorted(changed)}


def spark_sources(lock_path: Path) -> dict:
    try:
        profiles = json.loads(lock_path.read_text())["profiles"]
        commit = json.loads(fetch(f"https://api.github.com/repos/{SPARK_REPO}/commits/HEAD"))
        head = commit["sha"]
        if not re.fullmatch("[0-9a-f]{40}", head):
            raise ValueError("expected a full upstream commit SHA")
        # Use one immutable revision for every comparison, even if the branch moves.
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda profile: compare_spark(profile, head), profiles))
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
        return {"status": "unavailable", "detail": str(exc)}
    status = "partial" if any(row["status"] == "unavailable" for row in results) else "checked"
    return {"status": status, "upstream_commit": head, "profiles": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "evidence", nargs="*", type=Path, help="log files or run directories (default: artifacts/ and runs/)"
    )
    parser.add_argument("--limit", type=int, default=12, help="maximum number of recent files to inspect")
    parser.add_argument("--offline", action="store_true", help="use local evidence only and skip upstream requests")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    for path in args.evidence:
        if not (path.is_file() or path.is_dir()):
            parser.error(f"evidence file or directory does not exist: {path}")

    version_lines = (ROOT / "config/stack-versions.env").read_text().splitlines()
    versions = dict(
        line.split("=", 1) for line in version_lines if line.strip() and not line.lstrip().startswith("#")
    )
    lock = ROOT / "config/model-catalog/nvidia-spark.json"
    report = {
        "checked_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform_target": versions["DYNAMO_PLATFORM_VERSION"],
        "evidence": recent_evidence(args.evidence or [ROOT / "artifacts", ROOT / "runs"], args.limit),
        "dynamo_release": {"status": "offline"} if args.offline else latest_dynamo(),
        "spark_sources": {"status": "offline"} if args.offline else spark_sources(lock),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
