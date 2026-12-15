"""Fetching the conventions registry with git, against a local repository so it runs offline."""

import subprocess
from pathlib import Path

import pytest

from beacon.adapters.semconv_registry import RegistryError, fetch_model, load_registry

REGISTRY = """
file_format: definition/2
attributes:
  - key: gen_ai.operation.name
    type:
      members:
        - id: chat
          value: "chat"
"""


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    repo = tmp_path / "upstream"
    (repo / "model" / "gen-ai").mkdir(parents=True)
    (repo / "model" / "gen-ai" / "registry.yaml").write_text(REGISTRY)
    _git(repo, "init", "--quiet", "--initial-branch", "main")
    _git(repo, "add", ".")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "--quiet", "-m", "init")
    _git(repo, "tag", "v0.1.0")
    return repo


@pytest.mark.parametrize("ref", ["main", "v0.1.0"])
def test_fetch_model_clones_a_branch_or_tag(upstream: Path, tmp_path: Path, ref: str) -> None:
    model = fetch_model(ref, tmp_path / ref, url=upstream.as_uri())
    assert set(load_registry(model).operations) == {"chat"}


def test_fetch_model_reports_an_unknown_ref(upstream: Path, tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match="could not fetch"):
        fetch_model("v9.9.9", tmp_path / "missing", url=upstream.as_uri())
