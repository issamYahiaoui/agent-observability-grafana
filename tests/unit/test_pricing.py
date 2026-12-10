"""The price table: lookup, cost, validation, the generated collector rule, and every fixture's cost."""

import json
import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from beacon.adapters.fixture_files import FixtureDirectory
from beacon.adapters.price_file import load_price_table, parse_price_table
from beacon.cli import COST_RULES, PRICES, main
from beacon.domain.conventions import INFERENCE_OPERATIONS
from beacon.domain.pricing import ModelPrice, PriceTable, PriceTableError, cost_usd, render_cost_rules

MINI = ModelPrice("gpt-4o-mini", 0.15, 0.075, 0.6)
FOUR_O = ModelPrice("gpt-4o", 2.5, 1.25, 10.0)


def _table(models: list[dict[str, Any]]) -> str:
    return json.dumps({"models": models})


def test_first_matching_prefix_sets_the_price() -> None:
    table = PriceTable((MINI, FOUR_O))
    assert table.price_for("gpt-4o-mini-2024-07-18") == MINI
    assert table.price_for("gpt-4o-2024-08-06") == FOUR_O
    assert table.price_for("llama-3") is None


def test_a_prefix_shadowed_by_an_earlier_one_is_rejected() -> None:
    with pytest.raises(PriceTableError, match="never matches"):
        PriceTable((FOUR_O, MINI))


def test_cost_bills_cached_input_at_the_cached_rate() -> None:
    # 160 input of which 96 cached, 24 output: (64 * 0.15 + 96 * 0.075 + 24 * 0.6) / 1e6
    assert cost_usd(MINI, 160, 96, 24) == pytest.approx(3.12e-05)


@pytest.mark.parametrize(
    "entry",
    [
        {"prefix": "gpt-4o", "input": -1, "cached_input": 0, "output": 0},
        {"prefix": "GPT 4o", "input": 1, "cached_input": 0, "output": 0},
        {"prefix": "gpt-4o", "input": 1, "output": 0},
        {"prefix": "gpt-4o", "input": 1, "cached_input": 0, "output": 0, "currency": "EUR"},
    ],
)
def test_invalid_entries_are_rejected(entry: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parse_price_table(_table([entry]))


def test_an_empty_table_is_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_price_table(_table([]))


def test_rule_escapes_dots_and_keeps_first_match() -> None:
    table = parse_price_table(_table([{"prefix": "gpt-4.1", "input": 2, "cached_input": 0.5, "output": 8}]))
    rules = render_cost_rules(table)
    assert (
        'set(span.cache["p"], [2.0, 0.5, 8.0]) where span.cache["p"] == nil '
        'and IsMatch(span.cache["model"], "^gpt-4\\\\.1")'
    ) in rules


def test_committed_cost_rule_is_generated_from_the_price_table() -> None:
    assert COST_RULES.read_text() == render_cost_rules(load_price_table(PRICES))


def test_prices_check_fails_when_the_rule_drifts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "cost.yaml"
    out.write_text(COST_RULES.read_text().replace("0.075", "0.08"))
    assert main(["prices", "--check", "--out", str(out)]) == 1
    assert "out of date" in capsys.readouterr().out
    assert main(["prices", "--out", str(out)]) == 0
    assert main(["prices", "--check", "--out", str(out)]) == 0


def _inference_spans(expected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        s["attributes"]
        for s in expected
        if s["attributes"].get("gen_ai.operation.name") in INFERENCE_OPERATIONS
        and "gen_ai.usage.input_tokens" in s["attributes"]
    ]


def test_every_fixture_inference_span_costs_what_the_table_says(fixtures: FixtureDirectory) -> None:
    table = load_price_table(PRICES)
    checked = 0
    for fixture in fixtures.all():
        assert fixture.expected is not None, fixture.name
        for attrs in _inference_spans(fixture.expected):
            model = attrs.get("gen_ai.response.model") or attrs["gen_ai.request.model"]
            price = table.price_for(model)
            if price is None or "gen_ai.usage.output_tokens" not in attrs:
                assert "beacon.cost.usd" not in attrs, (fixture.name, model)
                continue
            want = cost_usd(
                price,
                attrs["gen_ai.usage.input_tokens"],
                attrs.get("gen_ai.usage.cache_read.input_tokens", 0),
                attrs["gen_ai.usage.output_tokens"],
            )
            assert math.isclose(attrs["beacon.cost.usd"], want, rel_tol=1e-6), (fixture.name, model)
            checked += 1
    assert checked > 0
