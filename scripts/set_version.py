"""Write the release version into the Python package and the plugin (called by semantic-release)."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(version: str) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", version):
        raise SystemExit(f"not a version: {version}")
    for path, pattern, template in (
        (ROOT / "pyproject.toml", r'^version = "[^"]+"', f'version = "{version}"'),
        (ROOT / "src/beacon/__init__.py", r'^__version__ = "[^"]+"', f'__version__ = "{version}"'),
        (ROOT / "plugin/package.json", r'^  "version": "[^"]+"', f'  "version": "{version}"'),
    ):
        text, n = re.subn(pattern, template, path.read_text(), count=1, flags=re.M)
        if n != 1:
            raise SystemExit(f"version line not found in {path}")
        path.write_text(text)


if __name__ == "__main__":
    main(sys.argv[1])
