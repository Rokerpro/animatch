import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { Link } from "react-router-dom";
import { getErrorMessage } from "../api/client";
import { usePlanningPick } from "../api/hooks";
import { cardMeta } from "./formatMeta";
import { PosterImage } from "./PosterImage";

// The API accepts this many shown titles; older ones may come up again.
const MAX_SEEN = 200;

export function PlanningPick({
  mature,
  onClose,
}: {
  mature: boolean;
  onClose: () => void;
}) {
  const [seen, setSeen] = useState<number[]>([]);
  const panelRef = useRef<HTMLElement>(null);
  const pick = usePlanningPick(seen, mature);
  const anime = pick.data;

  useEffect(() => panelRef.current?.focus(), []);

  function pickAnother() {
    // aria-disabled keeps keyboard focus on the button, so ignore clicks here.
    if (pick.isFetching) return;
    if (!anime) {
      void pick.refetch();
      return;
    }
    // A repeated title means the server started over, so start over here too.
    setSeen(
      seen.includes(anime.id)
        ? [anime.id]
        : [...seen, anime.id].slice(-MAX_SEEN)
    );
  }

  return (
    <section
      aria-labelledby="planning-pick-title"
      className="planning-pick"
      id="planning-pick"
      ref={panelRef}
      tabIndex={-1}
    >
      <div className="planning-pick-head">
        <h2 className="subheading" id="planning-pick-title">
          Picked from Planning
        </h2>
        <button
          aria-label="Close pick"
          className="icon-button"
          onClick={onClose}
          type="button"
        >
          <X aria-hidden="true" size={20} strokeWidth={1.5} />
        </button>
      </div>
      <div className="planning-pick-body">
        {anime && (
          <Link
            aria-hidden="true"
            className="planning-pick-cover"
            tabIndex={-1}
            to={`/anime/${anime.id}`}
          >
            <PosterImage
              alt=""
              color={anime.coverColor}
              src={anime.coverImage}
            />
          </Link>
        )}
        <div className="planning-pick-copy">
          <div
            aria-atomic="true"
            aria-busy={pick.isFetching}
            aria-live="polite"
          >
            {anime ? (
              <>
                <Link className="planning-pick-title" to={`/anime/${anime.id}`}>
                  {anime.title}
                </Link>
                <p className="my-list-meta">{cardMeta(anime, true)}</p>
                <p className="reason-text">{anime.reason}</p>
                {!pick.isPlaceholderData &&
                  seen[seen.length - 1] === anime.id && (
                    <p className="reason-text">
                      This is the only planned title ready to pick.
                    </p>
                  )}
              </>
            ) : pick.isFetching ? (
              <p>Picking a title…</p>
            ) : pick.isError ? (
              <p>{getErrorMessage(pick.error, "Could not pick a title.")}</p>
            ) : (
              <p>
                Nothing to pick right now. Titles that are not released yet, or
                that you marked as not interested, are left out.
              </p>
            )}
          </div>
          <button
            aria-disabled={pick.isFetching}
            className="secondary-action"
            onClick={pickAnother}
            type="button"
          >
            {pick.isFetching
              ? "Picking…"
              : anime
                ? "Pick another"
                : "Try again"}
          </button>
        </div>
      </div>
    </section>
  );
}
