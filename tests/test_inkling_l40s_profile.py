import shlex
import unittest

from test_inkling_sglang_profile import PORTABLE, ROOT, graph_services, resolve


PROFILE = ROOT / "values/thinkingmachines/inkling-2-mini/l40s/tp2-pp1-dp1.yaml"


class InklingL40STests(unittest.TestCase):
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
            "--max-num-batched-tokens": "4096", "--max-num-seqs": "4",
            "--gpu-memory-utilization": "0.90", "--kv-cache-dtype": "auto",
        }.items():
            with self.subTest(flag=flag):
                self.assertEqual(argv.count(flag), 1)
                self.assertEqual(argv[argv.index(flag) + 1], value)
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
        self.assertEqual(frontend["image"], services["VllmWorker"]["extraPodSpec"]["mainContainer"]["image"])
        self.assertNotIn("gpu", frontend["resources"]["limits"])
        self.assertIn({"name": "CUDA_VISIBLE_DEVICES", "value": ""}, frontend["env"])
        argv = shlex.split(frontend["args"][0].split("exec python3 -m dynamo.frontend", 1)[1].replace("\\\n", " "))
        for flag, expected in [("--dyn-chat-processor", "vllm"), ("--tool-call-parser", "inkling"), ("--reasoning-parser", "inkling")]:
            self.assertEqual(argv[argv.index(flag) + 1], expected)
