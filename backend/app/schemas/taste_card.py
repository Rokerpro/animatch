"""Request and response schemas for taste cards and compatibility."""

from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.schemas.anime import AnimeCard, BaseSchema
from app.schemas.mal_import import ListService, ListUsername


class CardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # mal_username is the name older frontends send.
    username: ListUsername = Field(
        validation_alias=AliasChoices("username", "mal_username")
    )
    service: ListService = "mal"


class CompatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    a: ListUsername
    b: ListUsername
    a_service: ListService = "mal"
    b_service: ListService = "mal"

    @model_validator(mode="after")
    def different_users(self) -> "CompatRequest":
        if self.a_service == self.b_service and self.a.lower() == self.b.lower():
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
    service: ListService = "mal"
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
    service_a: ListService = "mal"
    service_b: ListService = "mal"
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
