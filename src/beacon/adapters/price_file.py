"""collector/prices.json: the model price table the collector's cost rule is generated from."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat

from beacon.domain.pricing import ModelPrice, PriceTable


class PriceEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    prefix: str = Field(pattern=r"^[a-z0-9][a-z0-9._:/-]*$")
    input: NonNegativeFloat
    cached_input: NonNegativeFloat
    output: NonNegativeFloat


class PriceFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    comment: str = Field(default="", alias="$comment")
    models: list[PriceEntry] = Field(min_length=1)


def parse_price_table(text: str) -> PriceTable:
    """Validate prices.json text; raises pydantic.ValidationError or PriceTableError."""
    entries = PriceFile.model_validate_json(text).models
    return PriceTable(tuple(ModelPrice(e.prefix, e.input, e.cached_input, e.output) for e in entries))


def load_price_table(path: Path) -> PriceTable:
    return parse_price_table(path.read_text())
