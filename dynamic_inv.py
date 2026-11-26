#!/usr/bin/env python3

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def get_inventory():
    source = os.environ.get("DYNAMIC_INVENTORY_SOURCE")

    if not source:
        raise RuntimeError("DYNAMIC_INVENTORY_SOURCE is not set")

    inventory_file = Path(source).read_text().strip()

    if not inventory_file:
        raise RuntimeError(f"Inventory source file is empty: {source}")

    result = subprocess.run(
        [
            "ansible-inventory",
            "-i", inventory_file,
            "--list",
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--host")
    args = parser.parse_args()

    try:
        inventory = get_inventory()

        if args.host:
            inventory = (
                inventory.get("_meta", {})
                .get("hostvars", {})
                .get(args.host, {})
            )

        print(json.dumps(inventory, indent=2))

    except subprocess.CalledProcessError as exc:
        print(exc.stderr, file=sys.stderr)
        sys.exit(1)

    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
