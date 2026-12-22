"""Request and response schemas for taste cards and compatibility."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.anime import AnimeCard, BaseSchema

MALUsername = Annotated[
    str, Field(min_length=2, max_length=16, pattern=r"^[A-Za-z0-9_-]+$")
]


class CardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mal_username: MALUsername


class CompatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: MALUsername
    b: MALUsername

    @model_validator(mode="after")
    def different_users(self) -> "CompatRequest":
        if self.a.lower() == self.b.lower():
            raise ValueError("Enter two different usernames.")
        return self


class UnusualOpinion(BaseSchema):
    anime: AnimeCard
    rating: int
    average: int


class Disagreement(BaseSchema):
    anime: AnimeCard
    rating_a: int
    rating_b: int


class TasteCardData(BaseSchema):
    username: str
    archetype: str
    tagline: str
    roast: str
    top_genres: list[str]
    top_tags: list[str]
    rated_count: int
    unusual_opinion: UnusualOpinion | None = None
    picks: list[AnimeCard]


class CompatData(BaseSchema):
    username_a: str
    username_b: str
    match: int = Field(ge=0, le=100)
    summary: str
    shared_count: int
    shared_favorites: list[AnimeCard]
    disagreement: Disagreement | None = None
    watch_together: list[AnimeCard]


class SavedCardResponse(BaseSchema):
    slug: str
    kind: Literal["card", "compat"]
    created_at: datetime
    card: TasteCardData | None = None
    compat: CompatData | None = None
