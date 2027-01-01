"""Request and response schemas for importing a MyAnimeList or AniList list."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ListService = Literal["mal", "anilist"]
ListUsername = Annotated[
    str, Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
]


class MALImportOptions(BaseModel):
    """The only supported import query option."""

    model_config = ConfigDict(extra="forbid")

    dry_run: bool = Field(
        default=False,
        description="Report the import without writing entries.",
    )


class MALUsernameImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: ListUsername = Field(description="Username on the chosen service.")
    service: ListService = "mal"


class MALUnmatchedEntry(BaseModel):
    title: str
    mal_id: int | None = Field(description="Null for AniList entries.")


class MALImportResponse(BaseModel):
    total_entries: int = Field(
        description=(
            "Number of anime entries in the import. MyAnimeList duplicates are counted, "
            "AniList duplicates are not."
        )
    )
    to_import: int = Field(
        description="Number of new list entries imported, or that would be imported in dry-run mode."
    )
    skipped_existing: int = Field(
        description="Entries already present on this user's list."
    )
    unmatched_count: int = Field(description="Anime not found in the local catalog.")
    unmatched: list[MALUnmatchedEntry] = Field(
        description="First 50 unmatched anime entries."
    )
