"""Minimal command-line entry points for the first control-plane milestone."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import unittest

from sciencersi.control.permissions import PermissionPolicy
from sciencersi.domain.patches import HarnessPatch
from sciencersi.hosts.toy import ToyHarness


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _capabilities(root: Path) -> int:
    host = ToyHarness(root)
    print(json.dumps(host.capabilities(), indent=2, sort_keys=True))
    return 0


def _validate_patch(path: Path) -> int:
    patch = HarnessPatch.from_dict(json.loads(path.read_text(encoding="utf-8")))
    policy = PermissionPolicy.from_file(PROJECT_ROOT / "configs" / "permissions.yaml")
    policy.validate_patch(patch)
    print(json.dumps({"patch_id": patch.patch_id, "patch_hash": patch.content_hash, "valid": True}, indent=2))
    return 0


def _snapshot(root: Path) -> int:
    host = ToyHarness(root)
    snapshot_id = host.snapshot()
    print(json.dumps({"snapshot_id": snapshot_id, "config": host.render()}, indent=2, sort_keys=True))
    return 0


def _dry_run() -> int:
    suite = unittest.defaultTestLoader.discover(
        start_dir=str(PROJECT_ROOT / "tests" / "dry_run"),
        top_level_dir=str(PROJECT_ROOT),
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sciencersi")
    subcommands = parser.add_subparsers(dest="command", required=True)

    capabilities = subcommands.add_parser("capabilities", help="Show ToyHarness capabilities")
    capabilities.add_argument("--root", type=Path, default=Path("runtime") / "toy")

    validate = subcommands.add_parser("validate-patch", help="Validate a JSON HarnessPatch without applying it")
    validate.add_argument("patch", type=Path)

    snapshot = subcommands.add_parser("snapshot", help="Create a ToyHarness snapshot")
    snapshot.add_argument("--root", type=Path, default=Path("runtime") / "toy")

    subcommands.add_parser("dry-run", help="Run DR-01 through DR-08")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "capabilities":
            return _capabilities(args.root)
        if args.command == "validate-patch":
            return _validate_patch(args.patch)
        if args.command == "snapshot":
            return _snapshot(args.root)
        if args.command == "dry-run":
            return _dry_run()
    except (OSError, ValueError, PermissionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
