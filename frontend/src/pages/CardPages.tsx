import { useState, type FormEvent, type ReactNode } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getErrorMessage } from "../api/client";
import type {
  AnimeCardData,
  CompatData,
  SavedCard,
  TasteCardData,
} from "../api/types";
import { serviceNames, useListService } from "../api/useListService";
import { AnimeCard } from "../components/AnimeCard";
import { AuthError } from "../components/AuthLayout";
import { PageTitle } from "../components/PageTitle";
import { PosterGrid } from "../components/PosterGrid";
import { ServiceChoice } from "../components/ServiceChoice";
import { useToast } from "../components/useToast";
import "../styles/cards.css";

const cardKey = (slug: string) => ["card", slug] as const;

function useSavedCard(slug: string) {
  return useQuery({
    queryKey: cardKey(slug),
    queryFn: () => api.savedCard(slug),
    retry: false,
  });
}

/** Creates a card and opens its page. */
function useCreate<T>(create: (input: T) => Promise<SavedCard>, base: string) {
  const navigate = useNavigate();
  const client = useQueryClient();
  return useMutation({
    mutationFn: create,
    onSuccess: (saved) => {
      client.setQueryData(cardKey(saved.slug), saved);
      navigate(`${base}/${saved.slug}`);
    },
  });
}

function UsernameField({
  label,
  site,
  value,
  onChange,
}: {
  label: string;
  site: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <input
        autoCapitalize="none"
        autoComplete="off"
        maxLength={20}
        minLength={2}
        onChange={(event) => onChange(event.target.value.trim())}
        pattern="[A-Za-z0-9_\-]+"
        placeholder={`${site} username`}
        required
        spellCheck={false}
        title={`${site} usernames use 2 to 20 letters, numbers, - or _`}
        value={value}
      />
    </label>
  );
}

function StartPage({
  title,
  subtitle,
  pending,
  pendingLabel,
  submitLabel,
  error,
  onSubmit,
  children,
}: {
  title: string;
  subtitle: string;
  pending: boolean;
  pendingLabel: string;
  submitLabel: string;
  error: unknown;
  onSubmit: () => void;
  children: ReactNode;
}) {
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!pending) onSubmit();
  }
  return (
    <section className="browse-page taste-start">
      <PageTitle lead={title} />
      <p className="page-subtitle">{subtitle}</p>
      <form className="taste-form" onSubmit={submit}>
        {children}
        {Boolean(error) && (
          <AuthError
            message={getErrorMessage(error, "Could not read that list.")}
          />
        )}
        <button className="primary-action" disabled={pending} type="submit">
          {pending ? pendingLabel : submitLabel}
        </button>
        <p className="field-hint">
          Works with public lists. Anyone with the link can see or delete the
          result.
        </p>
      </form>
    </section>
  );
}

function ShareActions({
  slug,
  children,
}: {
  slug: string;
  children: ReactNode;
}) {
  const { showToast } = useToast();
  const navigate = useNavigate();
  const client = useQueryClient();
  const remove = useMutation({
    mutationFn: () => api.deleteCard(slug),
    onSuccess: () => {
      navigate("/", { replace: true, state: { showHome: true } });
      client.removeQueries({ queryKey: cardKey(slug) });
      showToast("Card deleted", "success");
    },
    onError: (error) =>
      showToast(getErrorMessage(error, "Could not delete the card"), "error"),
  });
  function confirmDelete() {
    if (
      window.confirm(
        "Delete this card? Its link will stop working for everyone."
      )
    )
      remove.mutate();
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(api.cardShareUrl(slug));
      showToast("Link copied", "success");
    } catch {
      showToast("Could not copy the link", "error");
    }
  }
  return (
    <div className="taste-actions">
      <button
        className="primary-action"
        onClick={() => void copy()}
        type="button"
      >
        Copy link
      </button>
      <a
        className="secondary-action"
        download={`animatch-${slug}.png`}
        href={api.cardImageUrl(slug)}
      >
        Download image
      </a>
      {children}
      <button
        className="danger-action"
        disabled={remove.isPending}
        onClick={confirmDelete}
        type="button"
      >
        {remove.isPending ? "Deleting…" : "Delete card"}
      </button>
    </div>
  );
}

function TitleGrid({
  heading,
  items,
}: {
  heading: string;
  items: AnimeCardData[];
}) {
  if (!items.length) return null;
  return (
    <section className="taste-section">
      <h2 className="section-title">{heading}</h2>
      <PosterGrid animeIds={items.map((item) => item.id)} label={heading}>
        {items.map((item) => (
          <AnimeCard anime={item} key={item.id} />
        ))}
      </PosterGrid>
    </section>
  );
}

function SavedPage({
  slug,
  render,
  startPath,
}: {
  slug: string;
  render: (saved: SavedCard) => ReactNode;
  startPath: string;
}) {
  const saved = useSavedCard(slug);
  if (saved.isPending)
    return (
      <section className="browse-page page-top">
        <p>Loading…</p>
      </section>
    );
  const content = saved.data && render(saved.data);
  if (!content)
    return (
      <section className="browse-page taste-start">
        <PageTitle lead="Card not found" />
        <p className="page-subtitle">
          {getErrorMessage(saved.error, "This card does not exist.")}
        </p>
        <div className="taste-actions">
          <Link className="primary-action" to={startPath}>
            Make a new one
          </Link>
        </div>
      </section>
    );
  return <section className="browse-page taste-page">{content}</section>;
}

function TasteCardView({ slug, card }: { slug: string; card: TasteCardData }) {
  const opinion = card.unusualOpinion;
  return (
    <>
      <header className="taste-panel">
        <p className="muted">
          {card.username}’s taste, from {card.ratedCount} rated anime
        </p>
        <PageTitle lead={card.archetype} />
        <p className="taste-tagline">{card.tagline}</p>
        <p className="taste-roast">{card.roast}</p>
        <ul aria-label="Favorite genres and themes" className="rec-chips">
          {[...card.topGenres, ...card.topTags].map((name) => (
            <li key={name}>{name}</li>
          ))}
        </ul>
        <ShareActions slug={slug}>
          <Link
            className="secondary-action"
            to={`/match?a=${encodeURIComponent(card.username)}&service=${card.service ?? "mal"}`}
          >
            Compare with a friend
          </Link>
        </ShareActions>
      </header>
      {opinion && (
        <section className="taste-section">
          <h2 className="section-title">Most unusual opinion</h2>
          <p>
            <Link className="text-link" to={`/anime/${opinion.anime.id}`}>
              {opinion.anime.title}
            </Link>{" "}
            got {opinion.rating} out of 10 from {card.username}. The average is{" "}
            {(opinion.average / 10).toFixed(1)}.
          </p>
        </section>
      )}
      <TitleGrid heading="Lesser-known picks" items={card.picks} />
    </>
  );
}

function CompatView({ slug, compat }: { slug: string; compat: CompatData }) {
  const clash = compat.disagreement;
  return (
    <>
      <header className="taste-panel">
        <p className="muted">
          {compat.usernameA} and {compat.usernameB}
        </p>
        <PageTitle lead={`${compat.match}% match`} />
        <p className="taste-roast">{compat.summary}</p>
        <ShareActions slug={slug}>
          <Link className="secondary-action" to="/match">
            Compare someone else
          </Link>
        </ShareActions>
      </header>
      {clash && (
        <section className="taste-section">
          <h2 className="section-title">Biggest disagreement</h2>
          <p>
            <Link className="text-link" to={`/anime/${clash.anime.id}`}>
              {clash.anime.title}
            </Link>
            : {compat.usernameA} gave it {clash.ratingA}, {compat.usernameB}{" "}
            gave it {clash.ratingB}.
          </p>
        </section>
      )}
      <TitleGrid heading="Watch together" items={compat.watchTogether} />
      <TitleGrid heading="Favorites you share" items={compat.sharedFavorites} />
    </>
  );
}

function CardStart() {
  const [username, setUsername] = useState("");
  const choice = useListService();
  const create = useCreate(api.createCard, "/card");
  return (
    <StartPage
      error={create.error}
      onSubmit={() => create.mutate({ username, service: choice.service })}
      pending={create.isPending}
      pendingLabel="Reading list…"
      submitLabel="Get your card"
      subtitle={`Enter ${choice.malEnabled ? "a MyAnimeList or AniList" : "an AniList"} username to see what the list says about its owner. No account needed.`}
      title="Get your Taste Card"
    >
      <ServiceChoice legend="Which site is the list on?" {...choice} />
      <UsernameField
        label="Username"
        site={serviceNames[choice.service]}
        onChange={setUsername}
        value={username}
      />
    </StartPage>
  );
}

function CompatStart() {
  const [search] = useSearchParams();
  const [a, setA] = useState(search.get("a") ?? "");
  const [b, setB] = useState("");
  const choiceA = useListService(
    search.get("service") === "anilist" ? "anilist" : "mal"
  );
  const choiceB = useListService();
  const create = useCreate(api.createCompat, "/match");
  return (
    <StartPage
      error={create.error}
      onSubmit={() =>
        create.mutate({
          a,
          b,
          a_service: choiceA.service,
          b_service: choiceB.service,
        })
      }
      pending={create.isPending}
      pendingLabel="Comparing lists…"
      submitLabel="Check compatibility"
      subtitle={`Compare two ${choiceA.malEnabled ? "MyAnimeList or AniList" : "AniList"} users and find something you would both watch.`}
      title="Check compatibility"
    >
      <ServiceChoice legend="First person’s site" {...choiceA} />
      <UsernameField
        label="First username"
        site={serviceNames[choiceA.service]}
        onChange={setA}
        value={a}
      />
      <ServiceChoice legend="Second person’s site" {...choiceB} />
      <UsernameField
        label="Second username"
        site={serviceNames[choiceB.service]}
        onChange={setB}
        value={b}
      />
    </StartPage>
  );
}

export function TasteCardPage() {
  const { slug } = useParams();
  if (!slug) return <CardStart />;
  return (
    <SavedPage
      render={({ card }) => card && <TasteCardView card={card} slug={slug} />}
      slug={slug}
      startPath="/card"
    />
  );
}

export function CompatPage() {
  const { slug } = useParams();
  if (!slug) return <CompatStart />;
  return (
    <SavedPage
      render={({ compat }) =>
        compat && <CompatView compat={compat} slug={slug} />
      }
      slug={slug}
      startPath="/match"
    />
  );
}
