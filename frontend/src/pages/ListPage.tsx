import { useEffect, useRef, useState } from "react";
import { Download } from "lucide-react";
import {
  Link,
  Navigate,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import { ApiError, api, getErrorMessage } from "../api/client";
import { useList, useListStats, useUpcomingEpisodes } from "../api/hooks";
import type { ListSort, ListStatus } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { safeNextPath } from "../auth/nextPath";
import {
  ListControl,
  ListProgressControl,
  ListRatingControl,
} from "../components/ListControls";
import { listStatusLabels, listStatuses } from "../components/listStatus";
import { Pagination } from "../components/Pagination";
import { PlanningPick } from "../components/PlanningPick";
import { PosterImage } from "../components/PosterImage";
import { ErrorState, PosterSkeleton } from "../components/RequestStates";
import { PageTitle } from "../components/PageTitle";
import { SearchInput } from "../components/SearchInput";
import { cardMeta, upcomingText } from "../components/formatMeta";
import "../styles/list.css";

const tabs: { value: ListStatus | "all"; label: string }[] = [
  { value: "all", label: "All" },
  ...listStatuses.map((status) => ({
    value: status,
    label: listStatusLabels[status],
  })),
];

export function ListPage() {
  const { user, authLoading, mature } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const searchRef = useRef<HTMLDivElement>(null);
  const pickButtonRef = useRef<HTMLButtonElement>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const q = params.get("q")?.trim() || undefined;
  const requestedStatus = params.get("status") as ListStatus | null;
  const selectedStatus = listStatuses.includes(requestedStatus as ListStatus)
    ? requestedStatus!
    : "all";
  const sortValue = params.get("sort") as ListSort | null;
  const sort: ListSort =
    sortValue === "rating" || sortValue === "title" ? sortValue : "updated";
  const page = Math.max(1, Number(params.get("page") ?? 1) || 1);
  const list = useList(
    {
      q,
      status: selectedStatus === "all" ? undefined : selectedStatus,
      sort,
      page,
      pageSize: 24,
      includeMature: mature,
    },
    Boolean(user) && !authLoading
  );
  const stats = useListStats(mature, Boolean(user) && !authLoading);
  const upcoming = useUpcomingEpisodes(mature, Boolean(user) && !authLoading);
  const nextEpisode = new Map(
    upcoming.data
      ?.filter((item) => Date.parse(item.airingAt) > Date.now())
      .map((item) => [item.animeId, upcomingText(item.episode, item.airingAt)])
  );
  const nextPath = safeNextPath(
    `${location.pathname}${location.search}`,
    "/list"
  );

  useEffect(() => {
    if (list.error instanceof ApiError && list.error.status === 401) {
      navigate(`/login?next=${encodeURIComponent(nextPath)}`, {
        replace: true,
      });
    }
  }, [list.error, navigate, nextPath]);

  function setParam(name: string, value: string | null) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    next.delete("page");
    setParams(next);
  }

  function selectTab(index: number) {
    const tab = tabs[index];
    tabRefs.current[index]?.focus();
    setParam("status", tab.value === "all" ? null : tab.value);
  }

  if (authLoading)
    return (
      <section className="browse-page">
        <p>Checking your account…</p>
      </section>
    );
  if (!user)
    return (
      <Navigate replace to={`/login?next=${encodeURIComponent("/list")}`} />
    );
  if (list.error instanceof ApiError && list.error.status === 401)
    return (
      <section className="browse-page">
        <p>Redirecting to sign in…</p>
      </section>
    );

  const overallTotal =
    stats.data?.total ?? (q ? undefined : list.data?.pageInfo.total);
  const tabCount = (value: ListStatus | "all") =>
    stats.data
      ? value === "all"
        ? stats.data.total
        : (stats.data.byStatus[value] ?? 0)
      : null;

  return (
    <section className="browse-page my-list-page">
      <header className="page-header">
        <div>
          <PageTitle lead="My List" />
          {overallTotal !== undefined && (
            <p className="page-subtitle list-total">
              {overallTotal} {overallTotal === 1 ? "title" : "titles"}. Track
              episodes, rate what you finish.
            </p>
          )}
        </div>
        <div className="page-header-aside list-heading-actions">
          {Boolean(stats.data?.byStatus.planning) && (
            <button
              aria-controls={pickOpen ? "planning-pick" : undefined}
              aria-expanded={pickOpen}
              className="secondary-action"
              onClick={() => setPickOpen((open) => !open)}
              ref={pickButtonRef}
              type="button"
            >
              Pick one for me
            </button>
          )}
          <Link className="text-link" to="/import">
            Import your list
          </Link>
          <details className="list-export">
            <summary>
              <Download aria-hidden="true" size={18} strokeWidth={1.5} />
              Export
            </summary>
            <div className="list-export-menu">
              <a download href={api.listExportUrl("json", mature)}>
                Export JSON
              </a>
              <a download href={api.listExportUrl("xml", mature)}>
                Export for MyAnimeList
              </a>
            </div>
          </details>
        </div>
      </header>
      {pickOpen && (
        <PlanningPick
          key={String(mature)}
          mature={mature}
          onClose={() => {
            setPickOpen(false);
            pickButtonRef.current?.focus();
          }}
        />
      )}
      <div className="list-controls-row">
        <div
          aria-label="Filter list by status"
          className="list-status-tabs"
          onKeyDown={(event) => {
            const current = tabs.findIndex(
              (tab) => tab.value === selectedStatus
            );
            if (event.key === "ArrowRight") {
              event.preventDefault();
              selectTab((current + 1) % tabs.length);
            }
            if (event.key === "ArrowLeft") {
              event.preventDefault();
              selectTab((current - 1 + tabs.length) % tabs.length);
            }
            if (event.key === "Home") {
              event.preventDefault();
              selectTab(0);
            }
            if (event.key === "End") {
              event.preventDefault();
              selectTab(tabs.length - 1);
            }
          }}
          role="tablist"
          tabIndex={0}
        >
          {tabs.map((tab, index) => {
            const count = tabCount(tab.value);
            return (
              <button
                aria-selected={selectedStatus === tab.value}
                className="list-status-tab"
                id={`list-tab-${tab.value}`}
                key={tab.value}
                onClick={() =>
                  setParam("status", tab.value === "all" ? null : tab.value)
                }
                ref={(node) => {
                  tabRefs.current[index] = node;
                }}
                role="tab"
                tabIndex={selectedStatus === tab.value ? 0 : -1}
                type="button"
              >
                {tab.label}
                {count !== null && (
                  <span aria-hidden="true" className="list-tab-count">
                    {count}
                  </span>
                )}
              </button>
            );
          })}
        </div>
        <div className="list-search" ref={searchRef}>
          <SearchInput
            formLabel="Search my list"
            label="Search your titles"
            path="/list"
            placeholder="Search my list"
          />
        </div>
        <label className="list-sort-control">
          <span>Sort</span>
          <select
            aria-label="Sort list"
            onChange={(event) => setParam("sort", event.target.value)}
            value={sort}
          >
            <option value="updated">Recently updated</option>
            <option value="rating">Rating</option>
            <option value="title">Title</option>
          </select>
        </label>
      </div>
      <section
        aria-labelledby={`list-tab-${selectedStatus}`}
        className="list-tabpanel"
        id="my-list-panel"
        role="tabpanel"
      >
        <p className="sr-only" role="status">
          {q && list.data && !list.isPlaceholderData
            ? `${list.data.pageInfo.total} ${list.data.pageInfo.total === 1 ? "title matches" : "titles match"} “${q}”`
            : ""}
        </p>
        {list.isError ? (
          <ErrorState
            message={getErrorMessage(list.error, "Could not load your list.")}
            onRetry={() => void list.refetch()}
          />
        ) : !list.data ? (
          <PosterSkeleton count={12} />
        ) : list.data.items.length ? (
          <>
            <ul aria-label="Your titles" className="my-list-rows">
              {list.data.items.map((entry) => (
                <li className="my-list-row" key={entry.id}>
                  <Link
                    aria-hidden="true"
                    className="my-list-cover"
                    tabIndex={-1}
                    to={`/anime/${entry.animeId}`}
                  >
                    <PosterImage
                      alt=""
                      color={entry.anime.coverColor}
                      src={entry.anime.coverImage}
                    />
                  </Link>
                  <div className="my-list-copy">
                    <Link
                      className="my-list-title"
                      to={`/anime/${entry.animeId}`}
                    >
                      {entry.anime.title}
                    </Link>
                    <p className="my-list-meta">
                      {cardMeta(entry.anime, true)}
                    </p>
                    {entry.status === "watching" &&
                      nextEpisode.has(entry.animeId) && (
                        <p className="my-list-next">
                          {nextEpisode.get(entry.animeId)}
                        </p>
                      )}
                  </div>
                  <div className="my-list-progress">
                    {entry.status !== "planning" && (
                      <ListProgressControl
                        anime={entry.anime}
                        status={entry.status}
                        rating={entry.rating}
                        progress={entry.progress}
                      />
                    )}
                  </div>
                  <div className="my-list-rating">
                    <span aria-hidden="true" className="my-list-label">
                      Rating
                    </span>
                    <ListRatingControl
                      anime={entry.anime}
                      status={entry.status}
                      rating={entry.rating}
                    />
                  </div>
                  <ListControl
                    anime={entry.anime}
                    status={entry.status}
                    rating={entry.rating}
                    variant="icon"
                  />
                </li>
              ))}
            </ul>
            <Pagination
              page={page}
              lastPage={Math.max(
                1,
                Math.ceil(list.data.pageInfo.total / list.data.pageInfo.perPage)
              )}
            />
          </>
        ) : list.isPlaceholderData ? (
          <div aria-busy="true" className="empty-recommendations">
            <p>Loading titles…</p>
          </div>
        ) : q ? (
          <div className="empty-recommendations">
            <p>
              {selectedStatus === "all"
                ? `No titles in your list match “${q}”.`
                : `No titles in ${listStatusLabels[selectedStatus]} match “${q}”.`}
            </p>
            <button
              className="secondary-action"
              onClick={() => {
                setParam("q", null);
                searchRef.current?.querySelector("input")?.focus();
              }}
              type="button"
            >
              Clear search
            </button>
          </div>
        ) : (
          <div className="empty-recommendations">
            <p>
              {selectedStatus === "all"
                ? "Your list is empty. Take the quiz to find anime to add."
                : `No titles in ${listStatusLabels[selectedStatus]} yet.`}
            </p>
            <div className="empty-list-actions">
              <Link className="primary-action" to="/quiz">
                Take the quiz
              </Link>
              <Link className="secondary-action" to="/import">
                Import your list
              </Link>
            </div>
          </div>
        )}
      </section>
    </section>
  );
}
