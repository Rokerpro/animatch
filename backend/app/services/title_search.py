"""Shared title lookup and close-match suggestions for SQLite and PostgreSQL."""

import re
from difflib import SequenceMatcher

from sqlalchemy import Text, and_, cast, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.text import normalize_title_search, sanitize_fts_query
from app.models.anime import Anime

# Each word is one more pass over the titles on PostgreSQL.
MAX_WORDS = 12

# SQLite's FTS tokenizer ignores these accents; PostgreSQL has to be told to.
_ACCENTED = "áàâäãåāéèêëēíìîïīóòôöõōúùûüūñç"
_PLAIN = "aaaaaaaeeeeeiiiiioooooouuuuunc"
_STRIP_ACCENTS = str.maketrans(_ACCENTED, _PLAIN)


def title_search_clause(query: str | None, dialect: str) -> ColumnElement[bool] | None:
    """Titles containing every word of the query; the last word may be unfinished."""
    expression = sanitize_fts_query(normalize_title_search(query))
    if not expression:
        return None
    if dialect == "postgresql":
        names = func.concat_ws(
            " ",
            Anime.title_romaji,
            Anime.title_english,
            Anime.title_native,
            cast(Anime.synonyms, Text),
        )
        names = func.translate(
            func.lower(normalized_title_column(names)), _ACCENTED, _PLAIN
        )
        # Words hold only letters, digits and "_", so they are safe in a pattern.
        words = re.findall(r"\w+", expression.translate(_STRIP_ACCENTS))[:MAX_WORDS]
        patterns = [rf"\m{word}\M" for word in words[:-1]] + [rf"\m{words[-1]}"]
        # shortcut: scans every title, fine for a few thousand; add a tsvector
        # column with an index if the catalog grows far past that.
        return and_(*(names.regexp_match(pattern) for pattern in patterns))
    return text(
        "anime.id IN (SELECT rowid FROM anime_fts " "WHERE anime_fts MATCH :match_q)"
    ).bindparams(match_q=expression)


def title_filter_clause(query: str | None, dialect: str) -> ColumnElement[bool] | None:
    """Filter for a ``q`` parameter, or None when it holds nothing to search for."""
    cleaned = normalize_title_search(query)
    if not cleaned:
        return None
    clause = title_search_clause(cleaned, dialect)
    if clause is not None:
        return clause
    # Only search operators such as "and" are left: match them as a substring.
    pattern = f"%{cleaned}%"
    return or_(
        Anime.title_romaji.ilike(pattern),
        Anime.title_english.ilike(pattern),
        Anime.title_native.ilike(pattern),
    )


def normalized_title_column(column):
    """Return a SQL expression matching title apostrophe normalization."""
    expression = column
    for mark in ("‘", "’", "ʼ", "`"):
        expression = func.replace(expression, mark, "'")
    return func.replace(expression, "'", "")


async def find_title_matches(
    db: AsyncSession, query: str, limit: int = 5
) -> list[Anime]:
    """Find title matches using the same normalized FTS clause as the API."""
    clause = title_search_clause(query, db.get_bind().dialect.name)
    if clause is None:
        return []
    statement = (
        select(Anime)
        .where(clause)
        .order_by(Anime.popularity.desc(), Anime.id.asc())
        .limit(limit)
    )
    result = await db.execute(statement)
    return list(result.scalars().all())


async def closest_title_matches(
    db: AsyncSession, query: str, limit: int = 5
) -> list[Anime]:
    """Return the closest catalog title names for a failed title lookup."""
    normalized_query = normalize_title_search(query)
    result = await db.execute(select(Anime))
    rows = list(result.scalars().all())

    def similarity(anime: Anime) -> tuple[float, int, int]:
        titles = [anime.title_english, anime.title_romaji, anime.title_native]
        ratio = max(
            (
                SequenceMatcher(
                    None, normalized_query, normalize_title_search(title)
                ).ratio()
                for title in titles
                if title
            ),
            default=0.0,
        )
        return (-ratio, -(anime.popularity or 0), anime.id)

    return sorted(rows, key=similarity)[:limit]
