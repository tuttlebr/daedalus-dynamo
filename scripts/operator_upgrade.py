"""Plan supported Dynamo minor transitions and migrate saved Helm overrides."""

import argparse
import json
import re
import sys
from pathlib import Path


def minor(version):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.\d+", version)
    if not match:
        raise ValueError(f"expected a released platform version, got {version!r}")
    return tuple(map(int, match.groups()))


def platform_steps(current, target, bridge):
    """Return every chart to apply, including a same-minor values reconciliation."""
    source, destination = minor(current), minor(target)
    if source[0] != destination[0] or not 0 <= destination[1] - source[1] <= 2:
        raise ValueError(f"no reviewed upgrade path from {current} to {target}")
    if destination[1] - source[1] == 2:
        if minor(bridge) != (source[0], source[1] + 1):
            raise ValueError(f"{bridge} does not bridge {current} and {target}")
        return [bridge, target]
    return [target]


def migrate_values(release, values):
    """Keep explicit installation settings, excluding obsolete chart switches."""
    if release == "grove":
        installer = values.setdefault("crdInstaller", {})
        installer.pop("enabled", None)
        installer["upgradeCRDs"] = True
    elif release == "platform":
        operator = values.setdefault("dynamo-operator", {})
        operator.pop("dgdrV1Beta2", None)
        if operator.get("namespaceRestriction", {}).get("enabled") or not operator.get(
            "upgradeCRD", True
        ):
            raise ValueError("this workflow requires operator-managed cluster-wide CRDs")
        for name in ("grove", "kai-scheduler"):
            if values.get("global", {}).get(name, {}).get("install"):
                raise ValueError(f"expected an externally managed {name} release")
    return values


def needs_upgrade(installed, overrides, preview):
    """Compare user values and chart version, ignoring Helm's revision and hook metadata."""
    return (
        installed != preview["chart"]["metadata"]["version"]
        or (overrides or {}) != (preview["config"] or {})
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    steps = commands.add_parser("steps")
    for field in ("current", "target", "bridge"):
        steps.add_argument(field)
    values = commands.add_parser("values")
    values.add_argument("release", choices=["grove", "platform"])
    compare = commands.add_parser("compare")
    compare.add_argument("installed")
    compare.add_argument("overrides", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "steps":
            print(*platform_steps(args.current, args.target, args.bridge))
        elif args.command == "compare":
            saved = json.loads(args.overrides.read_text(encoding="utf-8"))
            changed = needs_upgrade(args.installed, saved, json.load(sys.stdin))
            print("upgrade" if changed else "current")
        else:
            json.dump(migrate_values(args.release, json.load(sys.stdin) or {}), sys.stdout)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
