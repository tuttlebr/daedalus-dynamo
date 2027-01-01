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


def lora_fixture():
    """Keep the optional LoRA chart tests independent of the serving recipe."""
    values = yaml.safe_load(Path(values_path(PROFILE)).read_text())
    del values["worker"]["inklingGguf"]
    values["worker"]["loraAdapter"] = {
        "name": "fixture-adapter", "rank": 32, "kernelProfile": "inkling-l40s-r32",
        "repository": "fixture/adapter", "revision": "a" * 40, "subfolder": "vllm",
        "configSha256": "b" * 64, "weightsSha256": "c" * 64,
    }
    return values


class InklingL40STests(unittest.TestCase):
    def test_published_weights_replace_codex_without_changing_the_client_id(self):
        manifest = subprocess.check_output(
            ["helm", "template", "inkling", "charts/dynamo-model", "-f", values_path(PROFILE)],
            cwd=ROOT, text=True,
        )
        self.assertNotIn("inkling-codex", manifest)
        self.assertNotIn("kind: DynamoModel", manifest)
        self.assertNotIn("--enable-lora", manifest)
        self.assertNotIn("DYN_LORA_ENABLED", manifest)
        self.assertNotIn("lora-kernels", manifest)
        spec = graph_services(PROFILE)["services"]
        worker = spec["VllmWorker"]
        self.assertNotIn("modelRef", worker)
        main = worker["extraPodSpec"]["mainContainer"]
        env = {item["name"]: item["value"] for item in main["env"]}
        self.assertEqual(env["MODEL_NAME"], "thinkingmachines/Inkling-2-Mini")
        script = main["args"][0]
        self.assertIn("OBLITERATUS/Inkling-2-Mini-OBLITERATED", script)
        self.assertIn("Inkling-2-Mini-OBLITERATED-v2e-IQ4_NL.gguf", script)
        self.assertIn("c36a0ec6815b53feb95be185bdab6fac0241bcc0", script)
        self.assertIn("94bc6170c525c67a679c49b01c596b3474ed2ebb1f5779ae1b70c0d74cf7ae84", script)
        self.assertNotIn("INKLING_GGUF", str(spec["Frontend"]))
        self.assertNotIn("INKLING_GGUF", str(graph_services(PORTABLE)))

    def test_gguf_rejects_adapter_unpinned_support_and_invalid_file(self):
        for option in (
            "worker.useModelCacheSnapshot=false",
            "modelexpress.modelRevision=main",
            "worker.inklingGguf.file=../other.gguf",
            "worker.inklingGguf.sha256=bad",
            "worker.inklingGguf.revision=main",
            "worker.loraAdapter.name=fixture-adapter",
        ):
            with self.subTest(option=option):
                result = subprocess.run(
                    ["helm", "template", "inkling", "charts/dynamo-model", "-f", values_path(PROFILE),
                     "--set", option], cwd=ROOT, capture_output=True,
                )
                self.assertNotEqual(result.returncode, 0)

    def test_optional_adapter_uses_the_base_worker_and_verified_vllm_files(self):
        config = lora_fixture()
        manifest = subprocess.check_output(
            ["helm", "template", "inkling", "charts/dynamo-model", "-f", "-"], input=yaml.safe_dump(config),
            cwd=ROOT, text=True,
        )
        docs = {doc["kind"]: doc for doc in yaml.safe_load_all(manifest) if doc}
        adapter = config["worker"]["loraAdapter"]
        spec = docs["DynamoModel"]["spec"]
        worker = docs["DynamoGraphDeployment"]["spec"]["services"]["VllmWorker"]
        self.assertEqual(spec["modelType"], "lora")
        self.assertEqual(spec["modelName"], "fixture-adapter")
        self.assertEqual(spec["baseModelName"], config["model"]["id"])
        self.assertEqual(worker["modelRef"]["name"], spec["baseModelName"])
        directory = f'/model/loras/fixture-adapter/{adapter["revision"]}'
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
