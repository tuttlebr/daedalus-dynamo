"""Check the worker-only kernel profile without installing vLLM on the host."""

import difflib
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from test_inkling_l40s_profile import PROFILE
from test_inkling_sglang_profile import ROOT, values_path


def render(*settings, base_only=False):
    values = yaml.safe_load(Path(values_path(PROFILE)).read_text())
    if base_only:
        del values["worker"]["loraAdapter"]
    cmd = ["helm", "template", "inkling", "charts/dynamo-model", "-f", "-"]
    for setting in settings:
        cmd.extend(["--set", setting])
    return subprocess.run(
        cmd, cwd=ROOT, input=yaml.safe_dump(values), text=True, capture_output=True,
    )


def services(*settings, base_only=False):
    result = render(*settings, base_only=base_only)
    if result.returncode:
        raise AssertionError(result.stderr)
    docs = yaml.safe_load_all(result.stdout)
    graph = next(d for d in docs if d and d["kind"] == "DynamoGraphDeployment")
    return graph["spec"]["services"]


def worker_shell(graph):
    return graph["VllmWorker"]["extraPodSpec"]["mainContainer"]["args"][0]


def installer():
    shell = worker_shell(services())
    return shell[shell.index("install_inkling_kernels()"):shell.index("install_inkling_lora()")]


def install(script, root):
    return subprocess.run(
        ["bash", "-euc", 'python3() { printf %s "$root"; }\n' + script],
        env={**os.environ, "root": root}, capture_output=True, text=True, check=True,
    )


class InklingKernelProfileTests(unittest.TestCase):
    def test_only_worker_gets_the_profile(self):
        enabled = services()
        disabled = services("worker.inklingKernelProfile=null")
        self.assertEqual(enabled["Frontend"], disabled["Frontend"])
        self.assertNotIn("install_inkling_kernels", str(enabled["Frontend"]))
        self.assertIn("install_inkling_kernels", worker_shell(enabled))
        self.assertNotIn("install_inkling_kernels", worker_shell(disabled))
        self.assertIn("install_inkling_lora", worker_shell(disabled))
        base = worker_shell(services(base_only=True))
        self.assertIn("install_inkling_kernels", base)
        self.assertNotIn("install_inkling_lora", base)
        for script in (base, worker_shell(enabled), worker_shell(disabled)):
            subprocess.run(["bash", "-n"], input=script, text=True, check=True)

    def test_requires_matching_hardware_and_model_even_without_lora(self):
        for setting in (
            "model.id=other/checkpoint",
            "model.backendFramework=sglang",
            "model.deploymentMode=dgdr",
            "worker.gpu=1",
            "worker.vllmOptions.tensor-parallel-size=1",
            r"worker.nodeSelector.nvidia\.com/gpu\.product=NVIDIA-H100",
        ):
            with self.subTest(setting=setting):
                result = render(setting, base_only=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("worker.inklingKernelProfile requires", result.stderr)

    def test_checks_the_whole_patch_before_installing_and_allows_restart(self):
        setup = installer()
        # Substitute tiny files and their hashes for the image-owned Python
        # modules. Keep the rendered installer, including its actual patch flags.
        start = setup.index("\n", setup.index("<<'INKLING_KERNELS'")) + 1
        end = setup.index("\nINKLING_KERNELS\n", start)
        files = re.findall(r"^--- a/(\w+\.py)$", setup[start:end], re.M)
        self.assertEqual(files, [
            "moe_sm90.py", "attention_l40s.py", "attention.py", "attention_sm90.py",
        ])
        original = {name: f"# {name}\n" for name in files}
        tuned = {name: text + "enabled = True\n" for name, text in original.items()}
        patch = "".join(
            line for name in files for line in difflib.unified_diff(
                original[name].splitlines(True), tuned[name].splitlines(True),
                fromfile=f"a/{name}", tofile=f"b/{name}",
            )
        )
        setup = setup[:start] + patch + setup[end + 1:]
        hashes = re.findall(r"^([a-f0-9]{64})  (\w+\.py)$", setup, re.M)
        self.assertEqual(len(hashes), 2 * len(files))
        for (old, name), contents in zip(hashes, [tuned] * len(files) + [original] * len(files)):
            setup = setup.replace(old, hashlib.sha256(contents[name].encode()).hexdigest())

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp, "vllm/models/inkling2/nvidia/ops")
            directory.mkdir(parents=True)
            for name, text in original.items():
                (directory / name).write_text(text)

            def run(script, expected):
                result = install(script, tmp)
                self.assertEqual({p.name: p.read_text() for p in directory.iterdir()}, expected)
                return result.stdout + result.stderr

            bad = setup.replace("+enabled = True", "+enabled = False")
            self.assertIn("Skipping Inkling", run(bad, original))
            for filename in files:
                # Simulate a read-only target after every staged digest passed.
                fault = f'mv() {{ [[ "$3" != "{filename}" ]] && command mv "$@"; }}\n'
                self.assertIn("Skipping Inkling", run(fault + setup, original))
            # A failed restore must not start vLLM with mixed versions.
            fault = (
                'mv() { [[ "$3" != attention_l40s.py && "$2" != */original/* ]] '
                '&& command mv "$@"; }\n'
            )
            with self.assertRaises(subprocess.CalledProcessError) as raised:
                install(fault + setup, tmp)
            self.assertIn("Could not restore", raised.exception.stderr)
            (directory / files[0]).write_text(original[files[0]])
            for _ in range(2):
                self.assertIn("Using Inkling", run(setup, tuned))
            (directory / files[-1]).write_text("different vLLM\n")
            changed = {**tuned, files[-1]: "different vLLM\n"}
            self.assertIn("Skipping Inkling", run(setup, changed))

    @unittest.skipUnless(os.getenv("INKLING_OPS_DIR"), "requires the pinned vLLM operator sources")
    def test_packaged_patch_on_worker_sources(self):
        source = Path(os.environ["INKLING_OPS_DIR"])
        setup = installer()
        files = re.findall(r"^--- a/(\w+\.py)$", setup, re.M)
        self.assertEqual(len(files), 4)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp, "vllm/models/inkling2/nvidia/ops")
            directory.mkdir(parents=True)
            for name in files:
                shutil.copyfile(source / name, directory / name)
            for _ in range(2):
                result = install(setup, tmp)
                self.assertIn("Using Inkling L40S TP2 kernels", result.stdout)
                for name in files:
                    patched = (directory / name).read_bytes()
                    self.assertNotEqual(patched, (source / name).read_bytes())
                    compile(patched, name, "exec")
