"""Closed, optional draft-only scenario assumption payload."""
from pydantic import BaseModel, ConfigDict, Field


class ScenarioAssumptionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=255)
    value: str = Field(min_length=1, max_length=1024)
    rationale: str = Field(min_length=1, max_length=2048)


class ScenarioAssumptionsReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    assumptions: list[ScenarioAssumptionEntry] = Field(max_length=50)
