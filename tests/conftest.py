import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from beacon.adapters.collector import CollectorNormaliser, collector_available
from beacon.adapters.fixture_files import FixtureDirectory

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def fixtures() -> FixtureDirectory:
    return FixtureDirectory(ROOT / "fixtures")


@pytest.fixture(scope="session")
def collector() -> Iterator[CollectorNormaliser]:
    if not collector_available():
        if os.environ.get("BEACON_REQUIRE_COLLECTOR"):
            pytest.fail("BEACON_REQUIRE_COLLECTOR is set but no collector can be started")
        pytest.skip("needs docker or BEACON_OTELCOL_BIN")
    with CollectorNormaliser() as running:
        yield running
