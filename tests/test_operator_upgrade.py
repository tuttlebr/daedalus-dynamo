"""Regression checks for the separately managed KAI, Grove and Dynamo releases."""

import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import operator_upgrade as upgrade  # noqa: E402


class OperatorUpgradeTests(unittest.TestCase):
    def test_upgrade_crosses_every_minor(self):
        self.assertEqual(
            upgrade.platform_steps("1.6.0", "1.8.0", "1.7.1"), ["1.7.1", "1.8.0"]
        )

    def test_resume_and_replay_do_not_downgrade(self):
        for installed in ("1.7.1", "1.8.0"):
            with self.subTest(installed=installed):
                self.assertEqual(
                    upgrade.platform_steps(installed, "1.8.0", "1.7.1"), ["1.8.0"]
                )

    def test_missing_or_wrong_bridge_stops_before_upgrade(self):
        for current, bridge in (("1.5.0", "1.7.1"), ("1.6.0", "1.6.2"), ("1.6.0", "")):
            with self.subTest(current=current, bridge=bridge), self.assertRaises(ValueError):
                upgrade.platform_steps(current, "1.8.0", bridge)

    def test_unreviewed_versions_are_rejected(self):
        for version in ("1.9.0", "2.0.0", "1.7.1-rc1", "1.7.x"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                upgrade.platform_steps(version, "1.8.0", "1.7.1")

    def test_grove_migrates_the_installer_without_losing_its_image(self):
        before = {"crdInstaller": {"enabled": True, "image": {"tag": "custom"}}}
        result = upgrade.migrate_values("grove", before)
        self.assertEqual(
            result, {"crdInstaller": {"upgradeCRDs": True, "image": {"tag": "custom"}}}
        )
        self.assertEqual(upgrade.migrate_values("grove", {}), {"crdInstaller": {"upgradeCRDs": True}})

    def test_platform_preserves_site_settings_and_drops_retired_switch(self):
        settings = {
            "nats": {"container": {"image": {"tag": "custom"}}},
            "dynamo-operator": {
                "dgdrV1Beta2": {"enabled": True, "plannerLiveRetune": True},
                "dynamo": {"groveTerminationDelay": "15m"},
            },
        }
        saved = upgrade.migrate_values("platform", settings)
        self.assertNotIn("dgdrV1Beta2", saved["dynamo-operator"])
        self.assertEqual(saved["nats"]["container"]["image"]["tag"], "custom")
        self.assertEqual(saved["dynamo-operator"]["dynamo"]["groveTerminationDelay"], "15m")

    def test_external_crds_and_bundled_schedulers_need_a_different_procedure(self):
        for values in (
            {"dynamo-operator": {"upgradeCRD": False}},
            {"dynamo-operator": {"namespaceRestriction": {"enabled": True}}},
            {"global": {"grove": {"install": True}}},
            {"global": {"kai-scheduler": {"install": True}}},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                upgrade.migrate_values("platform", values)

    def test_preview_detects_version_and_configuration_changes(self):
        saved = {"global": {"gpuSharing": True}}
        preview = {"chart": {"metadata": {"version": "v0.19.1"}}, "config": saved}
        self.assertTrue(upgrade.needs_upgrade("v0.18.6", saved, preview))
        self.assertFalse(upgrade.needs_upgrade("v0.19.1", saved, preview))
        self.assertTrue(upgrade.needs_upgrade("v0.19.1", {}, preview))

    def test_make_uses_the_pins_and_limits_the_controller_command(self):
        pins = dict(
            line.split("=", 1)
            for line in (ROOT / "config/stack-versions.env").read_text().splitlines()
            if line and not line.startswith("#")
        )
        for target, mode in (
            ("plan-dynamo-operator", "--plan"),
            ("upgrade-dynamo-operator", "--operator-only"),
            ("check-scheduling-resilience", "--check"),
        ):
            with self.subTest(target=target):
                output = subprocess.check_output(
                    ["make", "--no-print-directory", "-n", target],
                    cwd=ROOT,
                    text=True,
                    env={"PATH": "/usr/local/bin:/usr/bin:/bin", "EXPECTED_CONTEXT": "test"},
                )
                for key in ["GROVE_VERSION", "DYNAMO_PLATFORM_VERSION", "KAI_VERSION"]:
                    self.assertIn(f'{key}="{pins[key]}"', output)
                self.assertIn(f"scripts/install-scheduling-resilience.sh {mode}", output)
                self.assertNotIn("upgrade-stack.sh", output)

    def test_grove_owns_podgroup_cleanup(self):
        values = yaml.safe_load((ROOT / "config/kai-scheduler.yaml").read_text())
        self.assertEqual(values["scheduler"]["args"]["default-staleness-grace-period"], "-1s")


if __name__ == "__main__":
    unittest.main()
