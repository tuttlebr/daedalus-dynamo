"""Exercise the L40S profile with the pinned vLLM lookup dimensions."""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from test_inkling_l40s_profile import lora_fixture
from test_inkling_sglang_profile import ROOT


def render(*overrides):
    cmd = ["helm", "template", "inkling", "charts/dynamo-model", "-f", "-"]
    for setting in overrides:
        cmd.extend(["--set", setting])
    return subprocess.run(cmd, cwd=ROOT, input=yaml.safe_dump(lora_fixture()), text=True, capture_output=True)


def lookup(config, slices, tokens, k, n):
    # vLLM uses the nearest key for batch and matrix sizes, exact slice counts.
    entry = config["2"][str(slices)]
    for dimension in (tokens, k, n):
        entry = entry[min(entry, key=lambda key: abs(int(key) - dimension))]
    return entry


class InklingKernelTests(unittest.TestCase):
    def test_vllm_mounts_the_rank_32_tables_only_on_the_worker(self):
        result = render()
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = {doc["kind"]: doc for doc in yaml.safe_load_all(result.stdout) if doc}
        services = docs["DynamoGraphDeployment"]["spec"]["services"]
        pod = services["VllmWorker"]["extraPodSpec"]
        container = pod["mainContainer"]
        env = {v["name"]: v["value"] for v in container["env"]}
        mount = next(
            v for v in container["volumeMounts"]
            if v["mountPath"] == env["VLLM_TUNED_CONFIG_FOLDER"]
        )
        self.assertTrue(mount["readOnly"])
        volume = next(v for v in pod["volumes"] if v["name"] == mount["name"])
        self.assertEqual(volume["configMap"]["name"], docs["ConfigMap"]["metadata"]["name"])
        self.assertNotIn("VLLM_TUNED_CONFIG_FOLDER", str(services["Frontend"]))
        self.assertNotIn(mount["name"], str(services["Frontend"]))

        tables = docs["ConfigMap"]["data"]
        shrink = json.loads(tables["NVIDIA_L40S_SHRINK.json"])
        expand = json.loads(tables["NVIDIA_L40S_EXPAND_TRUE.json"])
        for slices, width, output in [
            (1, 1536, 2304), (1, 2304, 512), (4, 2304, 1536), (6, 2304, 1536)
        ]:
            for tokens in (
                1, 2, 3, 4, 5, 8, 16, 17, 24, 32, 33, 64, 127, 128, 129,
                511, 512, 513, 1024, 1536, 1537, 2048, 2049, 4096, 8192,
            ):
                with self.subTest(slices=slices, tokens=tokens, width=width):
                    a = lookup(shrink, slices, tokens, width, 32)
                    b = lookup(expand, slices, tokens, 32, output)
                    self.assertEqual(a["block_k"], 256 if tokens < 128 else 32)
                    self.assertEqual(b["block_k"], 32)
                    packed = slices > 1
                    if tokens < 128:
                        self.assertEqual(a["split_k"] * a["block_k"], width)
                        self.assertEqual(a["block_m"], 32 if packed and tokens > 32 else 16)
                        wide = packed and not 5 <= tokens <= 16
                        self.assertEqual(a["block_n"], 32 if wide else 16)
                    else:
                        self.assertEqual(a["split_k"], 8)
                        medium = tokens < (512 if packed else 1537)
                        self.assertEqual(a["block_m"], 64 if medium else 128)
                        self.assertEqual(a["block_n"], 32)
                        self.assertEqual(a["num_stages"], 3 if medium else 2)

                    if tokens <= 32:
                        tile = 64 if output == 2304 else 32
                        expected = (16, tile * (2 if tokens <= 4 else 1))
                    elif packed and tokens <= 2048:
                        expected = (64 if tokens < 512 else 128, 64)
                    elif not packed and tokens <= 1536:
                        expected = (32, 64)
                    else:
                        expected = (64, 128)
                    self.assertEqual((b["block_m"], b["block_n"]), expected)

        for tokens in (1, 4, 5, 8, 16, 24, 32, 33, 127, 128, 1536, 1537, 8192):
            logits = lookup(expand, 1, tokens, 32, 201024)
            self.assertEqual((logits["block_m"], logits["block_n"]), (64, 128))

    def test_disabling_tuning_keeps_both_models(self):
        result = render("worker.loraAdapter.kernelProfile=null")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kind: DynamoModel", result.stdout)
        self.assertIn("--enable-lora", result.stdout)
        self.assertNotIn("VLLM_TUNED_CONFIG_FOLDER", result.stdout)
        self.assertNotIn("lora-kernels", result.stdout)
        self.assertNotIn("install_inkling_lora", result.stdout)

    def test_embedded_draft_is_only_on_the_worker(self):
        result = render()
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = {d["kind"]: d for d in yaml.safe_load_all(result.stdout) if d}
        services = docs["DynamoGraphDeployment"]["spec"]["services"]
        self.assertNotIn("--speculative-config", str(services["Frontend"]))
        shell = services["VllmWorker"]["extraPodSpec"]["mainContainer"]["args"][0]
        argv = shlex.split(shell.split("exec python3 -m dynamo.vllm", 1)[1].replace("\\\n", " "))
        self.assertEqual(argv.count("--no-async-scheduling"), 1)
        self.assertNotIn("--async-scheduling", argv)
        self.assertNotIn("--no-async-scheduling", str(services["Frontend"]))
        self.assertEqual(argv.count("--speculative-config"), 1)
        self.assertEqual(
            json.loads(argv[argv.index("--speculative-config") + 1]),
            {"method": "dspark", "num_speculative_tokens": 7},
        )

    def test_draft_and_lora_kernel_profile_can_be_disabled_independently(self):
        no_draft = "worker.vllmOptions.speculative-config=null"
        no_tuning = "worker.loraAdapter.kernelProfile=null"
        for draft, tuning in [(True, False), (False, True), (False, False)]:
            args = ([] if draft else [no_draft]) + ([] if tuning else [no_tuning])
            with self.subTest(draft=draft, tuning=tuning):
                result = render(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("--speculative-config" in result.stdout, draft)
                self.assertEqual("VLLM_TUNED_CONFIG_FOLDER" in result.stdout, tuning)
                self.assertIn("--enable-lora --max-lora-rank 32", result.stdout)
                self.assertIn("kind: DynamoModel", result.stdout)

    def test_restore_async_batching_without_changing_the_adapter(self):
        result = render(
            "worker.vllmOptions.no-async-scheduling=null",
            "worker.vllmOptions.speculative-config=null",
            "worker.vllmOptions.max-num-batched-tokens=4096",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--no-async-scheduling", result.stdout)
        self.assertNotIn("--speculative-config", result.stdout)
        self.assertIn("--max-num-batched-tokens '4096'", result.stdout)
        self.assertIn("--enable-lora --max-lora-rank 32", result.stdout)

    def test_incompatible_kernel_shapes_are_rejected(self):
        for override in (
            "model.id=another/model",
            "worker.loraAdapter.rank=16",
            "worker.vllmOptions.tensor-parallel-size=1",
            r"worker.nodeSelector.nvidia\.com/gpu\.product=NVIDIA-A30",
        ):
            with self.subTest(override=override):
                result = render(override)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("inkling-l40s-r32 requires", result.stderr)

    def worker_setup(self):
        result = render()
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = {d["kind"]: d for d in yaml.safe_load_all(result.stdout) if d}
        services = docs["DynamoGraphDeployment"]["spec"]["services"]
        self.assertNotIn("install_inkling_lora", str(services["Frontend"]))
        shell = services["VllmWorker"]["extraPodSpec"]["mainContainer"]["args"][0]
        subprocess.run(["bash", "-n"], input=shell, text=True, check=True)
        return shell[shell.index("install_inkling_lora()"):shell.index("adapter_dir=")]

    def run_setup(self, setup, src):
        code = """python3() { printf '%s' "$fake_root"; }
export VLLM_TUNED_CONFIG_FOLDER=/opt/lora-kernels
""" + setup + '\necho "${VLLM_TUNED_CONFIG_FOLDER:-disabled}"'
        result = subprocess.run(
            ["bash", "-euc", code], env={**os.environ, "fake_root": str(src.parents[4])},
            text=True, check=True, capture_output=True,
        )
        self.assertEqual(list(src.parent.iterdir()), [src])
        return result.stdout.splitlines()[-1]

    def test_unrecognized_worker_keeps_its_code_and_kernel_defaults(self):
        setup = self.worker_setup()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "vllm/models/inkling2/nvidia/lora.py")
            src.parent.mkdir(parents=True)
            src.write_text("# New upstream build\n")
            self.assertEqual(self.run_setup(setup, src), "disabled")
            self.assertEqual(src.read_text(), "# New upstream build\n")

    @unittest.skipUnless(shutil.which("patch"), "requires the runtime's patch command")
    def test_worker_installs_only_verified_output_and_handles_restarts(self):
        # Reproduce the affected lines of the pinned helper without vendoring vLLM.
        setup = self.worker_setup()
        self.assertIn("out.is_contiguous()", setup)
        lines = ["\n"] * 247
        lines[237] = "    delta = out.new_zeros(out.shape[0], sum(sizes))\n"
        lines[244:246] = ["        sizes,\n", "    )\n"]
        lines[246] = "    out[:, : delta.shape[1]] += delta\n"
        source = "".join(lines)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "vllm/models/inkling2/nvidia/lora.py")
            src.parent.mkdir(parents=True)
            src.write_text(source)
            diff = ROOT / "charts/dynamo-model/files/inkling-l40s-r32.patch"
            expected = subprocess.check_output(
                ["patch", "--silent", "--fuzz=0", "-i", str(diff), "-o", "-", str(src)],
                text=True,
            )
            self.assertIn("out if direct else", expected)
            self.assertIn("add_inputs=True", expected)
            self.assertIn("if not direct:", expected)
            old_hash = hashlib.sha256(source.encode()).hexdigest()
            new_hash = hashlib.sha256(expected.encode()).hexdigest()
            verified, original = re.findall(r"[a-f0-9]{64}", setup)
            setup = setup.replace(original, old_hash)
            self.assertEqual(self.run_setup(setup, src), "disabled")
            self.assertEqual(src.read_text(), source)
            setup = setup.replace(verified, new_hash)
            for _ in range(2):
                self.assertEqual(self.run_setup(setup, src), "/opt/lora-kernels")
                self.assertEqual(src.read_text(), expected)
