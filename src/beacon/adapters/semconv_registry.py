"""Read the GenAI semantic conventions registry (its `model/` YAML) and fetch it at a git ref.

Only the parts the drift check needs are validated: attribute keys with their enum members,
metric and event names, and each one's `deprecated` block. Everything else in the files is
ignored, so new fields upstream do not break the check.
"""

import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from beacon.domain.drift import Deprecation, Registry

OPERATION_ATTRIBUTE = "gen_ai.operation.name"
REPOSITORY_URL = "https://github.com/open-telemetry/semantic-conventions-genai.git"


class RegistryError(RuntimeError):
    """The registry could not be fetched or read."""


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class DeprecatedBlock(_Lenient):
    reason: str = "uncategorized"
    renamed_to: str | None = None
    note: str = ""

    def to_domain(self) -> Deprecation:
        return Deprecation(self.reason, self.renamed_to, " ".join(self.note.split()))


class Member(_Lenient):
    value: str | int | float | bool
    deprecated: DeprecatedBlock | None = None


class EnumType(_Lenient):
    members: list[Member] = Field(default_factory=list[Member])


class AttributeDef(_Lenient):
    key: str
    type: EnumType | str | None = None
    deprecated: DeprecatedBlock | None = None


class NamedDef(_Lenient):
    name: str
    deprecated: DeprecatedBlock | None = None


class ModelFile(_Lenient):
    attributes: list[AttributeDef] = Field(default_factory=list[AttributeDef])
    metrics: list[NamedDef] = Field(default_factory=list[NamedDef])
    events: list[NamedDef] = Field(default_factory=list[NamedDef])


def _deprecation(block: DeprecatedBlock | None) -> Deprecation | None:
    return block.to_domain() if block else None


def _model_files(model_dir: Path) -> Iterator[ModelFile]:
    paths = sorted(model_dir.rglob("*.yaml"))
    if not paths:
        raise RegistryError(f"no YAML files under {model_dir}")
    for path in paths:
        raw: Any = yaml.safe_load(path.read_text())
        if isinstance(raw, dict):
            yield ModelFile.model_validate(raw)


def load_registry(model_dir: Path) -> Registry:
    """Read every YAML file under a registry's `model/` directory."""
    attributes: dict[str, Deprecation | None] = {}
    metrics: dict[str, Deprecation | None] = {}
    events: dict[str, Deprecation | None] = {}
    operations: dict[str, Deprecation | None] = {}
    for model in _model_files(model_dir):
        for attr in model.attributes:
            attributes[attr.key] = _deprecation(attr.deprecated)
            if attr.key == OPERATION_ATTRIBUTE and isinstance(attr.type, EnumType):
                operations |= {str(m.value): _deprecation(m.deprecated) for m in attr.type.members}
        metrics |= {m.name: _deprecation(m.deprecated) for m in model.metrics}
        events |= {e.name: _deprecation(e.deprecated) for e in model.events}
    if not operations:
        raise RegistryError(f"{model_dir} does not define the {OPERATION_ATTRIBUTE} enum")
    return Registry(attributes, metrics, events, operations)


def fetch_model(ref: str, dest: Path, url: str = REPOSITORY_URL) -> Path:
    """Shallow-clone the registry at a branch or tag into `dest`; returns its `model/` directory."""
    done = subprocess.run(
        ["git", "clone", "--quiet", "--depth", "1", "--branch", ref, url, str(dest)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if done.returncode != 0:
        raise RegistryError(f"could not fetch {url} at {ref}: {done.stderr.strip()}")
    return dest / "model"
