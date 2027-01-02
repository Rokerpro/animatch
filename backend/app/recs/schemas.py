"""Pydantic schemas for recommendation API responses."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.core.config import settings
from app.schemas.anime import AnimeCard


class ExplanationSchema(BaseModel):
    """Structured explanation attached to every recommendation result."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    shared_genres: list[str] = Field(default_factory=list)
    shared_tags: list[str] = Field(default_factory=list)
    seed_titles: list[str] = Field(default_factory=list)
    quiz_answers: list[str] = Field(default_factory=list)


class RecResult(AnimeCard):
    """A single recommendation result extending AnimeCard with explanation fields."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    reason: str = ""
    # None when the order doesn't come from a content match; cards then show no match.
    similarity: float | None = Field(default=None, ge=0.0, le=1.0)
    raw_cosine: float | None = None
    rank_sim: float | None = None
    rank_taste: float | None = None
    quality_score: float | None = None
    final_score: float | None = None
    pre_mmr_rank: int | None = None
    explanation: ExplanationSchema = Field(default_factory=ExplanationSchema)


class QuizAnswerRequest(BaseModel):
    """Request body for POST /api/recs/quiz."""

    answers: dict[str, str]  # {question_id: answer_id}
    n: int = Field(default=10, ge=1, le=50)
    include_mature: bool = Field(default=False, alias="includeMature")

    model_config = ConfigDict(populate_by_name=True)


class QuizResponse(BaseModel):
    """Response for the quiz endpoint."""

    results: list[RecResult]
    quiz_vec_stored: bool = Field(
        default=False,
        alias="quizVecStored",
        description="True if the quiz-derived taste vector was saved to the user profile.",
    )

    model_config = ConfigDict(populate_by_name=True)


class NewRecommendationsRequest(BaseModel):
    """Short quiz submitted for personalized discovery recommendations."""

    quiz_answers: dict[
        Annotated[str, Field(max_length=64)], Annotated[str, Field(max_length=64)]
    ] = Field(
        min_length=1, max_length=3, description="One to three approved quiz answers."
    )

    @field_validator("quiz_answers")
    @classmethod
    def validate_quiz_answers(cls, answers: dict[str, str]) -> dict[str, str]:
        from app.recs.quiz import NEW_QUIZ_QUESTION_IDS, validate_quiz_answers

        return validate_quiz_answers(
            answers, allowed_question_ids=NEW_QUIZ_QUESTION_IDS
        )


class NewRecommendationsResponse(BaseModel):
    results: list[RecResult]
    mode: Literal["novelty", "quiz_fallback"]


class PreviousNaturalLanguageState(BaseModel):
    """Inputs derived from an earlier request, echoed back for a follow-up."""

    quiz_answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    seed_titles: list[str] = Field(default_factory=list, max_length=5)

    model_config = ConfigDict(extra="forbid")

    @field_validator("seed_titles")
    @classmethod
    def limit_title_length(cls, value: list[str]) -> list[str]:
        return [title.strip()[:200] for title in value if title.strip()]


class NaturalLanguageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=settings.NL_MAX_CHARS)
    previous: PreviousNaturalLanguageState | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("text", mode="before")
    @classmethod
    def trim_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class UnderstoodQuizAnswer(BaseModel):
    question_id: str
    question_label: str
    answer_id: str
    answer_label: str


class UnderstoodSeedTitle(BaseModel):
    id: int
    title: str


class NaturalLanguageUnderstood(BaseModel):
    quiz_answers: list[UnderstoodQuizAnswer]
    matched_seed_titles: list[UnderstoodSeedTitle]
    unmatched_seed_titles: list[str]


class NaturalLanguageResponse(BaseModel):
    results: list[RecResult]
    understood: NaturalLanguageUnderstood
    message: str | None = None
    # Echo this as `previous` in the next request to refine these results.
    state: PreviousNaturalLanguageState | None = None


class FeaturesResponse(BaseModel):
    natural_language: bool
    mal_username_import: bool = False


class RecStartRequest(BaseModel):
    quiz_answers: dict[str, str] | None = None
    liked_ids: list[int] | None = Field(default=None, max_length=5)
    match_all: bool = Field(
        default=False,
        description="Only return titles that fit every liked title; needs at least 2.",
    )
    include_mature: bool = False
    limit: int = Field(default=20, ge=1, le=40)


class RecFeedbackResponse(BaseModel):
    """Titles the signed-in user asked not to be recommended."""

    anime_ids: list[int]
