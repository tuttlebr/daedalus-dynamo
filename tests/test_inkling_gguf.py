"""Exercise the actual Inkling GGUF startup shell without a cluster or Hub."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_inkling_l40s_profile import PROFILE
from test_inkling_sglang_profile import ROOT, graph_services, resolve


def worker_script():
    worker = graph_services(PROFILE)["services"]["VllmWorker"]
    return worker["extraPodSpec"]["mainContainer"]["args"][0]


class InklingGGUFTests(unittest.TestCase):
    def test_fetch_verify_and_reuse_only_the_pinned_gguf(self):
        script = worker_script()
        stage = script[script.index("export INKLING_SUPPORT_SNAPSHOT"):script.index("install_inkling_gguf()")]
        cfg = resolve(PROFILE)["worker"]["inklingGguf"]
        stage = stage.replace(cfg["sha256"], hashlib.sha256(b"test").hexdigest())
        with tempfile.TemporaryDirectory() as tmp:
            stage = stage.replace("/model/gguf/", f"{tmp}/gguf/")
            support = Path(tmp, "support")
            support.mkdir()
            for name in ("config.json", "generation_config.json", "hf_quant_config.json",
                         "processor_config.json", "special_tokens_map.json", "tokenizer.json",
                         "tokenizer_config.json", "chat_template.jinja", "mtp.safetensors",
                         "model-00001-of-00001.safetensors"):
                (support / name).write_bytes(b"fixture")
            prefix = f'model_path="{support}"\n'
            cold = """
            hf() {
                mkdir -p "$gguf_dir"
                printf '%s\\n' "$@" > "$gguf_dir/args"
                printf test > "$INKLING_GGUF_FILE"
            }
            """
            offline = "hf() { exit 99; }\n"
            directory = Path(tmp, "gguf", cfg["repository"], cfg["revision"])

            def run(hub, check=True):
                return subprocess.run(
                    ["bash", "-euc", prefix + hub + stage], check=check, capture_output=True,
                )

            run(cold)
            self.assertEqual((directory / "args").read_text().splitlines(), [
                "download", cfg["repository"], cfg["file"], "--revision", cfg["revision"],
                "--local-dir", str(directory), "--force-download",
            ])
            run(offline)
            for file in support.iterdir():
                link = directory / file.name
                if file.name.startswith("model-"):
                    self.assertFalse(link.exists())
                else:
                    self.assertTrue(link.samefile(file))
            (directory / cfg["file"]).write_bytes(b"wrong")
            result = run("hf() { :; }\n", check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"GGUF digest mismatch", result.stderr)
            run(cold)
            (support / "tokenizer.json").unlink()
            self.assertNotEqual(run(offline, check=False).returncode, 0)

    def test_modules_are_packaged_verbatim(self):
        script = worker_script()
        for name in ("inkling_gguf.py", "inkling_gguf_moe.py"):
            module = (ROOT / "charts/dynamo-model/files" / name).read_text()
            self.assertIn(module, script)
            compile(module, name, "exec")

    @unittest.skipUnless(os.getenv("INKLING_OPS_DIR"), "requires the pinned vLLM worker sources")
    def test_pinned_image_patch_and_incompatible_image_rejection(self):
        script = worker_script()
        setup = script[script.index("install_inkling_gguf()"):script.index("exec python3 -m dynamo.vllm")]
        setup = 'python3() { if [[ "$1" = -c ]]; then printf %s "$root"; else command python3 "$@"; fi; }\n' + setup
        source = Path(os.environ["INKLING_OPS_DIR"]).parent
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp, "vllm/models/inkling2/nvidia")
            dest.mkdir(parents=True)
            for name in ("model.py", "moe.py"):
                shutil.copyfile(source / name, dest / name)
            for expected in (True, True, False):
                if not expected:
                    (dest / "moe.py").write_text("# incompatible build\n")
                result = subprocess.run(
                    ["bash", "-euc", setup], env={**os.environ, "root": tmp}, capture_output=True,
                )
                self.assertEqual(result.returncode == 0, expected, result.stderr)
