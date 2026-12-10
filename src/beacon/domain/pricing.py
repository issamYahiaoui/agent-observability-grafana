"""Model list prices and the cost of one inference call, plus the collector rule they generate.

A price table is an ordered list of model-name prefixes; the first prefix a model starts with
sets its price. The same table produces the OTTL statements in collector/rules/cost.yaml, so the
collector and this module compute the same number.
"""

from dataclasses import dataclass

PER_TOKENS = 1_000_000


class PriceTableError(ValueError):
    """The price table cannot be used as written."""


@dataclass(frozen=True, slots=True)
class ModelPrice:
    """USD per million tokens for every model whose name starts with `prefix`."""

    prefix: str
    input: float
    cached_input: float
    output: float


@dataclass(frozen=True, slots=True)
class PriceTable:
    models: tuple[ModelPrice, ...]

    def __post_init__(self) -> None:
        for later_index, later in enumerate(self.models):
            for earlier in self.models[:later_index]:
                if later.prefix.startswith(earlier.prefix):
                    raise PriceTableError(
                        f"'{later.prefix}' never matches: '{earlier.prefix}' comes first; "
                        "list longer prefixes first"
                    )

    def price_for(self, model: str) -> ModelPrice | None:
        return next((p for p in self.models if model.startswith(p.prefix)), None)


def cost_usd(price: ModelPrice, input_tokens: float, cached_tokens: float, output_tokens: float) -> float:
    """Cost of one call. Input tokens include cached ones, which are billed at the cached rate."""
    uncached = input_tokens - cached_tokens
    total = uncached * price.input + cached_tokens * price.cached_input + output_tokens * price.output
    return total / PER_TOKENS


def _number(value: float) -> str:
    return repr(float(value))


def _ottl_prefix_pattern(prefix: str) -> str:
    # Prefixes are limited to [a-z0-9._:/-]; only "." is special in RE2. The backslash is doubled
    # because OTTL string literals unescape it once.
    return "^" + prefix.replace(".", "\\\\.")


def _price_statement(price: ModelPrice) -> str:
    values = ", ".join(_number(v) for v in (price.input, price.cached_input, price.output))
    return (
        f'          - set(span.cache["p"], [{values}]) where span.cache["p"] == nil '
        f'and IsMatch(span.cache["model"], "{_ottl_prefix_pattern(price.prefix)}")'
    )


_HEADER = """\
# GENERATED from collector/prices.json by `make prices`. Do not edit; CI fails if they differ.
# Cost in USD per inference span, from list prices per million tokens (input, cached input,
# output). The first model prefix that matches sets the price; models not listed get no cost.
# Cost has no GenAI convention yet, so it is beacon.cost.usd (see docs/adr/0004).
processors:
  transform/cost:
    error_mode: ignore
    trace_statements:
      - context: span
        conditions:
          - (span.attributes["gen_ai.operation.name"] == "chat" or span.attributes["gen_ai.operation.name"] == "generate_content" or span.attributes["gen_ai.operation.name"] == "text_completion") and span.attributes["gen_ai.usage.input_tokens"] != nil
        statements:
          - set(span.cache["model"], span.attributes["gen_ai.response.model"])
          - set(span.cache["model"], span.attributes["gen_ai.request.model"]) where span.cache["model"] == nil
"""

_FOOTER = """\
          - set(span.cache["cached"], 0) where span.attributes["gen_ai.usage.cache_read.input_tokens"] == nil
          - set(span.cache["cached"], span.attributes["gen_ai.usage.cache_read.input_tokens"]) where span.attributes["gen_ai.usage.cache_read.input_tokens"] != nil
          - set(span.attributes["beacon.cost.usd"], ((Double(span.attributes["gen_ai.usage.input_tokens"]) - Double(span.cache["cached"])) * Double(span.cache["p"][0]) + Double(span.cache["cached"]) * Double(span.cache["p"][1]) + Double(span.attributes["gen_ai.usage.output_tokens"]) * Double(span.cache["p"][2])) / 1000000.0) where span.cache["p"] != nil and span.attributes["gen_ai.usage.output_tokens"] != nil
"""


def render_cost_rules(table: PriceTable) -> str:
    """The collector rule file for a price table, one statement per model prefix, in order."""
    statements = "\n".join(_price_statement(p) for p in table.models)
    return f"{_HEADER}{statements}\n{_FOOTER}"
