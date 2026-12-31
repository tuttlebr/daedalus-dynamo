import hashlib
import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from test_inkling_sglang_profile import PORTABLE, ROOT, graph_services, resolve, values_path


PROFILE = ROOT / "values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml"


class InklingL40STests(unittest.TestCase):
    def test_codex_uses_the_base_worker_and_verified_vllm_files(self):
        manifest = subprocess.check_output(
            ["helm", "template", "inkling", "charts/dynamo-model", "-f", values_path(PROFILE)],
            cwd=ROOT, text=True,
        )
        docs = {doc["kind"]: doc for doc in yaml.safe_load_all(manifest) if doc}
        config = resolve(PROFILE)
        adapter = config["worker"]["loraAdapter"]
        spec = docs["DynamoModel"]["spec"]
        worker = docs["DynamoGraphDeployment"]["spec"]["services"]["VllmWorker"]
        self.assertEqual(spec["modelType"], "lora")
        self.assertEqual(spec["modelName"], "inkling-codex")
        self.assertEqual(spec["baseModelName"], config["model"]["id"])
        self.assertEqual(worker["modelRef"]["name"], spec["baseModelName"])
        directory = f'/model/loras/inkling-codex/{adapter["revision"]}'
        self.assertEqual(spec["source"]["uri"], f"file://{directory}/vllm")
        container = worker["extraPodSpec"]["mainContainer"]
        env = {item["name"]: item["value"] for item in container["env"]}
        self.assertEqual(env["DYN_LORA_ENABLED"], "true")
        shell = container["args"][0]
        argv = shlex.split(shell.split("exec python3 -m dynamo.vllm", 1)[1].replace("\\\n", " "))
        self.assertEqual(argv.count("--enable-lora"), 1)
        self.assertEqual(argv[argv.index("--max-lora-rank") + 1], "32")
        self.assertNotIn("--lora-modules", argv)
        self.assertNotIn("modelRef", graph_services(PORTABLE)["services"]["SglangWorker"])

        # Exercise the rendered startup script with a local stand-in for the Hub.
        stage = shell[shell.index("adapter_dir="):shell.index("model_path=")]
        self.assertIn("'vllm/adapter_config.json'", stage)
        self.assertIn("'vllm/adapter_model.safetensors'", stage)
        with tempfile.TemporaryDirectory() as tmp:
            stage = stage.replace(directory, tmp)
            for field, payload in [("configSha256", b"config"), ("weightsSha256", b"weights")]:
                stage = stage.replace(adapter[field], hashlib.sha256(payload).hexdigest())
            cold = """hf() {
                printf '%s\\n' "$@" > "$adapter_dir/download-args"
                mkdir -p "$adapter_dir/vllm"
                printf config > "$adapter_dir/vllm/adapter_config.json"
                printf weights > "$adapter_dir/vllm/adapter_model.safetensors"
            }
            """
            subprocess.run(["bash", "-euc", cold + stage], check=True)
            self.assertEqual(Path(tmp, "download-args").read_text().splitlines(), [
                "download", adapter["repository"], "--revision", adapter["revision"],
                "vllm/adapter_config.json", "vllm/adapter_model.safetensors", "--local-dir", tmp,
            ])
            subprocess.run(["bash", "-euc", "hf() { exit 99; }\n" + stage], check=True)
            for name in ("adapter_config.json", "adapter_model.safetensors"):
                with self.subTest(corrupt=name):
                    Path(tmp, "vllm", name).write_bytes(b"corrupt")
                    bad = subprocess.run(["bash", "-euc", "hf() { :; }\n" + stage], capture_output=True)
                    self.assertIn(b"LoRA digest mismatch", bad.stderr)
                    self.assertNotEqual(bad.returncode, 0)
                    # Repair the pair, then restart with the Hub unavailable.
                    subprocess.run(["bash", "-euc", cold + stage], check=True)
                    subprocess.run(["bash", "-euc", "hf() { exit 99; }\n" + stage], check=True)

    def test_two_gpu_worker_keeps_the_measured_prefill_settings(self):
        graph = graph_services(PROFILE)
        self.assertEqual(graph["backendFramework"], "vllm")
        worker = graph["services"]["VllmWorker"]
        self.assertEqual(worker["replicas"], 1)
        self.assertEqual(worker["resources"]["limits"]["gpu"], "2")
        self.assertEqual(worker["extraPodSpec"]["nodeSelector"]["nvidia.com/gpu.product"], "NVIDIA-L40S")
        shell = worker["extraPodSpec"]["mainContainer"]["args"][0]
        self.assertIn('snapshots/$MODEL_REVISION', shell)
        argv = shlex.split(shell.split("exec python3 -m dynamo.vllm", 1)[1].replace("\\\n", " "))
        for flag, value in {
            "--model": "${model_path}", "--served-model-name": "${MODEL_NAME}",
            "--tensor-parallel-size": "2", "--max-model-len": "524288",
            "--max-num-batched-tokens": "8192", "--max-num-seqs": "4",
            "--gpu-memory-utilization": "0.90", "--kv-cache-dtype": "auto",
        }.items():
            with self.subTest(flag=flag):
                self.assertEqual(argv.count(flag), 1)
                self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertEqual(argv.count("--compilation-config"), 1)
        compilation = json.loads(argv[argv.index("--compilation-config") + 1])
        self.assertEqual(compilation, {
            "prefill_cudagraph_capture_token_sizes": [
                1, 2, 4, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 128, 160, 192,
                256, 320, 384, 448, 512, 576, 640, 704, 768, 896, 1024, 1152, 1280,
            ],
        })
        self.assertIn("--enable-multimodal", argv)
        self.assertNotIn("--enforce-eager", argv)
        self.assertNotIn("--disable-custom-all-reduce", argv)
        self.assertNotIn("--frontend-decoding", argv)
        self.assertEqual(resolve(PROFILE)["recipe"]["screeningContextLength"], 524288)

    def test_frontend_and_storage_are_specific_to_the_l40s_release(self):
        cfg, gb10 = resolve(PROFILE), resolve(PORTABLE)
        self.assertEqual(cfg["modelexpress"]["modelRevision"], gb10["modelexpress"]["modelRevision"])
        for section, key in [("recipe", "release"), ("modelCache", "name"), ("redis", "name"), ("redis", "dataPvcName")]:
            self.assertNotEqual(cfg[section][key], gb10[section][key])
        services = graph_services(PROFILE)["services"]
        pod = services["Frontend"]["extraPodSpec"]
        self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], "amd64")
        frontend = pod["mainContainer"]
        worker = services["VllmWorker"]["extraPodSpec"]["mainContainer"]
        self.assertEqual(worker["image"], cfg["model"]["image"])
        self.assertEqual(frontend["image"], cfg["frontend"]["image"])
        self.assertNotEqual(frontend["image"], worker["image"])
        self.assertNotIn("gpu", frontend["resources"]["limits"])
        self.assertIn({"name": "CUDA_VISIBLE_DEVICES", "value": ""}, frontend["env"])
        argv = shlex.split(frontend["args"][0].split("exec python3 -m dynamo.frontend", 1)[1].replace("\\\n", " "))
        for flag, expected in [("--dyn-chat-processor", "vllm"), ("--tool-call-parser", "inkling"), ("--reasoning-parser", "inkling")]:
            self.assertEqual(argv[argv.index(flag) + 1], expected)
