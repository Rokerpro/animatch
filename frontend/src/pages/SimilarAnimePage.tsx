import type { CSSProperties } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useAnimeDetail, useBlend, useSimilar } from "../api/hooks";
import { useAuth } from "../auth/useAuth";
import { PosterGrid } from "../components/PosterGrid";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { RecommendationCard } from "../components/RecommendationCard";
import {
  EmptyState,
  ErrorState,
  PosterSkeleton,
} from "../components/RequestStates";
import { PosterImage } from "../components/PosterImage";
import { TitleAutocomplete } from "../components/TitleAutocomplete";
import { coverTone } from "../components/formatMeta";
import "../styles/similar.css";

export function SimilarAnimePage() {
  const id = Number(useParams().id);
  const [params, setParams] = useSearchParams();
  const withId = Number(params.get("with"));
  const blending = Boolean(withId) && withId !== id;
  const { mature } = useAuth();
  const anime = useAnimeDetail(id, mature);
  const other = useAnimeDetail(withId, mature, blending);
  const similar = useSimilar(id, mature, !blending);
  const blend = useBlend([id, withId], mature, blending);
  const second = blending ? other.data : undefined;
  const names = [anime.data?.title, second?.title]
    .filter(Boolean)
    .join(" and ");
  useDocumentTitle(names && `Anime like ${names}`);

  if (anime.isLoading) {
    return (
      <section className="browse-page page-top">
        <PosterSkeleton count={5} wide />
      </section>
    );
  }
  if (anime.isError || !anime.data) {
    return (
      <section className="browse-page page-top">
        <ErrorState message="Could not load the selected anime." />
      </section>
    );
  }

  const seed = anime.data;
  const results = blending ? blend : similar;
  const count = results.data?.length ?? 0;
  const tone = coverTone(seed.coverColor);
  const style = {
    ...(seed.coverColor ? { "--cover": seed.coverColor } : {}),
    ...(tone ? { "--accent": tone } : {}),
  } as CSSProperties;
  return (
    <section className="browse-page similar-page" style={style}>
      <header className="similar-hero">
        <div className="similar-cover">
          <PosterImage
            alt={seed.title}
            color={seed.coverColor}
            src={seed.coverImage}
          />
        </div>
        {second && (
          <div className="similar-cover">
            <PosterImage
              alt={second.title}
              color={second.coverColor}
              src={second.coverImage}
            />
          </div>
        )}
        <div className="similar-heading">
          <h1 className="similar-title">
            <span className="similar-lead">Anime like</span> {names}
          </h1>
          <p className="similar-count" role="status">
            {count > 0 &&
              `${count} ${count === 1 ? "match" : "matches"}${
                blending ? " for both" : ""
              }, ranked by shared genres and themes`}
          </p>
        </div>
        <Link
          className="secondary-action similar-open"
          to={`/anime/${seed.id}`}
        >
          Open {seed.title}
        </Link>
        <div className="similar-blend">
          <p>
            {blending
              ? "Blend with a different title"
              : "Love another one too? Find anime that fit both."}
          </p>
          <div className="similar-blend-controls">
            <TitleAutocomplete
              includeMature={mature}
              inputLabel="Second title to blend with"
              onSelect={(title) => setParams({ with: String(title.id) })}
              placeholder="Add a second title"
              selected={second ? [seed, second] : [seed]}
            />
            {blending && (
              <button
                className="secondary-action"
                onClick={() => setParams({})}
                type="button"
              >
                Remove second title
              </button>
            )}
          </div>
        </div>
      </header>
      {blending && other.isError ? (
        <ErrorState
          message="Pick another one, or remove it to see matches for the first title."
          title="The second title is not available"
        />
      ) : other.isLoading || results.isLoading ? (
        <PosterSkeleton count={5} wide />
      ) : results.isError ? (
        <ErrorState message="Could not load similar anime. Please try again." />
      ) : !results.data?.length ? (
        <EmptyState
          title={
            blending
              ? `No anime fits both ${names}.`
              : `No similar anime found for ${seed.title}.`
          }
        >
          {blending && <p>Try a different second title.</p>}
        </EmptyState>
      ) : (
        <PosterGrid
          animeIds={results.data.map((recommendation) => recommendation.id)}
          label={`Anime similar to ${names}`}
          wide
        >
          {results.data.map((recommendation) => (
            <RecommendationCard
              key={recommendation.id}
              recommendation={recommendation}
            />
          ))}
        </PosterGrid>
      )}
    </section>
  );
}
