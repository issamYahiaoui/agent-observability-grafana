"""Fixtures on disk: fixtures/<sdk>/{fixture.json,input.json,expected.json}."""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from beacon.adapters.otlp_json import parse_traces
from beacon.domain.fixtures import Fixture, FixtureMeta
from beacon.domain.spans import Span


class FixtureFile(BaseModel):
    """fixture.json: where a fixture came from and which GenAI operations it must produce."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sdk: str
    package: str
    version: str
    method: str
    recorder: str
    operations: list[str]


class FixtureDirectory:
    def __init__(self, root: Path) -> None:
        self._root = root

    def _load(self, folder: Path) -> Fixture:
        meta = FixtureFile.model_validate_json((folder / "fixture.json").read_text())
        expected_path = folder / "expected.json"
        expected: list[dict[str, Any]] | None = (
            json.loads(expected_path.read_text()) if expected_path.exists() else None
        )
        return Fixture(
            name=folder.name,
            meta=FixtureMeta(meta.sdk, meta.package, meta.version, meta.method, tuple(meta.operations)),
            payload=json.loads((folder / "input.json").read_text()),
            expected=expected,
        )

    def all(self) -> list[Fixture]:
        return [self._load(p) for p in sorted(self._root.iterdir()) if (p / "fixture.json").exists()]

    def save_expected(self, name: str, expected: list[dict[str, Any]]) -> None:
        (self._root / name / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")

    def traces(self) -> dict[str, list[Span]]:
        return {f.name: parse_traces(f.payload) for f in self.all()}
