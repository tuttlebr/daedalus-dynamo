import shlex
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model_values import resolve, values_path  # noqa: E402

PORTABLE = ROOT / "values/thinkingmachines/inkling-2-mini/dgx-spark/tp1-pp1-dp1.yaml"
COMPACT = ROOT / "values/production/inkling-2-mini.yaml"


def graph_services(path):
    manifest = subprocess.check_output(
        ["helm", "template", "inkling", "charts/dynamo-model", "-f", values_path(path)],
        cwd=ROOT, text=True,
    )
    graph = next(doc for doc in yaml.safe_load_all(manifest)
                 if doc and doc["kind"] == "DynamoGraphDeployment")
    return graph["spec"]


class InklingSglangTests(unittest.TestCase):
    def test_make_build_selects_the_arm64_base_for_each_recipe(self):
        for path, registry in [(PORTABLE, "docker.io/lmsysorg/sglang"),
                               (COMPACT, "daedalus.ddns.me:5050/btuttle/kernel-optimization/inkling-sglang")]:
            with self.subTest(path=path):
                model = resolve(path)["model"]
                plan = subprocess.check_output(["make", "-n", "build", str(path)], cwd=ROOT, text=True)
                self.assertTrue(model["buildBaseImage"].startswith(registry + "@sha256:"))
                self.assertIn(f'--build-arg "BASE_IMAGE={model["buildBaseImage"]}"', plan)
                self.assertIn('--platform "linux/arm64"', plan)
                self.assertIn(f'-t "{model["image"]}" -f "runtime/inkling-2-mini/Dockerfile"', plan)

    def test_graph_launches_sglang_with_the_pinned_checkpoint_and_capacity(self):
        spec = graph_services(PORTABLE)
        self.assertEqual(spec["backendFramework"], "sglang")
        worker = spec["services"]["SglangWorker"]
        self.assertEqual(worker["resources"]["limits"]["gpu"], "1")
        self.assertEqual(worker["extraPodSpec"]["nodeSelector"]["nvidia.com/gpu.product"], "NVIDIA-GB10")
        container = worker["extraPodSpec"]["mainContainer"]
        script = container["args"][0]
        self.assertIn('snapshots/$MODEL_REVISION', script)
        self.assertIn('exec python3 -m dynamo.sglang "${SGLANG_ARGS[@]}"', script)
        self.assertNotIn("dynamo.vllm", script)
        args = shlex.split(script.split("SGLANG_ARGS=(", 1)[1].split("\n)", 1)[0])
        for flag, value in {"--tp-size": "1", "--pp-size": "1", "--ep-size": "1", "--dp-size": "1",
                            "--attention-backend": "fa4", "--context-length": "524294",
                            "--max-total-tokens": "546432", "--max-running-requests": "4",
                            "--mem-fraction-static": "0.68", "--swa-full-tokens-ratio": "0.1301",
                            "--max-mamba-cache-size": "920"}.items():
            self.assertEqual(args[args.index(flag) + 1], value)
        self.assertEqual(resolve(PORTABLE)["recipe"]["screeningContextLength"], 524288)
        env = {item["name"]: item["value"] for item in container["env"]}
        self.assertEqual(env["MODEL_REVISION"], "7a67ae2314b44ef05c87fd1d4d311c58aaeb18f6")
        frontend = spec["services"]["Frontend"]["extraPodSpec"]["mainContainer"]
        self.assertEqual(container["image"], frontend["image"])
        self.assertNotIn("volumeMounts", frontend)
        self.assertNotIn("gpu", frontend["resources"]["limits"])

    def test_compact_image_mounts_runtime_libraries_for_both_roles(self):
        services = graph_services(COMPACT)["services"]
        self.assertEqual(services["ModelExpress"]["extraPodSpec"]["nodeSelector"]["kubernetes.io/arch"], "amd64")
        self.assertEqual(services["SglangWorker"]["resources"]["requests"]["memory"], "34Gi")
        for name in ["Frontend", "SglangWorker"]:
            with self.subTest(name=name):
                pod = services[name]["extraPodSpec"]
                volume = next(v for v in pod["volumes"] if v["name"] == "sglang-runtime")
                self.assertTrue(volume["nfs"]["readOnly"])
                mounts = [m for m in pod["mainContainer"]["volumeMounts"] if m["name"] == volume["name"]]
                self.assertEqual(len({m["subPath"] for m in mounts}), 8)
                for mount in mounts:
                    self.assertEqual(mount["mountPath"], "/" + mount["subPath"])
                    self.assertTrue(mount["readOnly"])
                self.assertTrue(any(m["subPath"] == "usr/local/cuda-13.0" for m in mounts))
