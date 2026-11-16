from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Stance = Literal[-2, -1, 0, 1, 2]


class Districts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    congressional: str
    state_senate: str
    state_house: str


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["CO"]
    county_fips: str
    county_name: str
    districts: Districts
    geocoded_at: str


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement_id: str
    stance: Stance | None


class Context(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_time_colorado_voter: bool | None = None


class Topic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic_id: str
    answered_count: int = Field(ge=0)
    stance: float | None = Field(ge=-2, le=2)
    stance_label: Literal["disagree", "mixed", "agree"] | None
    unsure: bool
    tier: int | None = Field(ge=1)


class Axis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: float | None = Field(ge=-1, le=1)
    confidence: float = Field(ge=0, le=1)
    label: str


class Axes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fiscal: Axis
    social: Axis


class Profile(BaseModel):
    """Mirror of the TypeScript Profile in frontend/src/lib/types.ts."""

    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    status: Literal["complete"]
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    updated_at: str
    location: Location
    answers: list[Answer]
    context: Context
    topics: list[Topic]
    axes: Axes
    top_issues: list[str]
    not_sure: list[str]
    importance_unsure: list[str]
