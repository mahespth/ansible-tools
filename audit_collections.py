#!/usr/bin/env python3

import json
import subprocess
from pathlib import Path
from datetime import datetime
import yaml

collections = json.loads(subprocess.check_output(
    ["ansible-galaxy", "collection", "list", "--format", "json"],
    text=True
))

print(f"{'COLLECTION':35} {'VERSION':12} {'MODIFIED':12} SOURCE")

for path, installed in collections.items():
    for name, details in installed.items():
        version = details["version"]
        metadata = Path(path) / f"{name}-{version}.info" / "GALAXY.yml"

        source = "UNKNOWN"
        modified = "UNKNOWN"

        if metadata.is_file():
            data = yaml.safe_load(metadata.read_text()) or {}
            source = data.get("server", "UNKNOWN")
            modified = datetime.fromtimestamp(
                metadata.stat().st_mtime
            ).strftime("%Y-%m-%d")

        print(f"{name:35} {version:12} {modified:12} {source}")
