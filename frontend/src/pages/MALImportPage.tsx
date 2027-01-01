import { type FormEvent, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { getErrorMessage } from "../api/client";
import { serviceNames, useListService } from "../api/useListService";
import { useMALImport, type MALImportSource } from "../api/useMALImport";
import type { MALImportResponse } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Upload, X } from "lucide-react";
import { PageTitle } from "../components/PageTitle";
import { ServiceChoice } from "../components/ServiceChoice";
import "../styles/import.css";

const MAX_FILE_SIZE = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ".xml,.gz,.xml.gz";
const USERNAME_PATTERN = /^[A-Za-z0-9_-]{2,20}$/;
const MAL_EXPORT_URL = "https://myanimelist.net/panel.php?go=export";

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function isAcceptedFile(file: File) {
  return /\.(xml|xml\.gz|gz)$/i.test(file.name);
}

export function MALImportPage() {
  const { user, authLoading } = useAuth();
  const fileInput = useRef<HTMLInputElement>(null);
  const mutation = useMALImport();
  const choice = useListService();
  const { service } = choice;
  const site = serviceNames[service];
  const [username, setUsername] = useState("");
  const [source, setSource] = useState<MALImportSource | null>(null);
  const [summary, setSummary] = useState<MALImportResponse | null>(null);
  const [completed, setCompleted] = useState(false);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);

  if (authLoading)
    return (
      <section className="browse-page">
        <p>Checking your account…</p>
      </section>
    );
  if (!user)
    return (
      <Navigate replace to={`/login?next=${encodeURIComponent("/import")}`} />
    );

  function chooseFile(candidate?: File) {
    if (!candidate) return;
    setError("");
    setSummary(null);
    setCompleted(false);
    mutation.reset();
    if (!isAcceptedFile(candidate)) {
      setSource(null);
      setError("Choose a MyAnimeList export file (.xml, .xml.gz, or .gz).");
      return;
    }
    if (candidate.size > MAX_FILE_SIZE) {
      setSource(null);
      setError("This file is larger than 5 MB. Choose a smaller export file.");
      return;
    }
    setSource({ kind: "file", file: candidate });
  }

  function submitUsername(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = username.trim();
    setSummary(null);
    setCompleted(false);
    mutation.reset();
    if (!USERNAME_PATTERN.test(trimmed)) {
      setError(
        `Enter your ${site} username: 2 to 20 letters, numbers, - or _.`
      );
      return;
    }
    const next: MALImportSource = {
      kind: "username",
      username: trimmed,
      service,
    };
    if (fileInput.current) fileInput.current.value = "";
    setSource(next);
    void submit(true, next);
  }

  async function submit(dryRun: boolean, current = source) {
    if (!current) return;
    setError("");
    try {
      const result = await mutation.mutateAsync({ source: current, dryRun });
      if (dryRun) setSummary(result);
      else {
        setSummary(result);
        setCompleted(true);
      }
    } catch (reason) {
      setError(
        getErrorMessage(
          reason,
          current.kind === "file"
            ? "Could not import your MyAnimeList file."
            : `Could not import that ${serviceNames[current.service]} list.`
        )
      );
    }
  }

  function reset() {
    setSource(null);
    setSummary(null);
    setCompleted(false);
    setError("");
    mutation.reset();
    if (fileInput.current) fileInput.current.value = "";
  }

  const resetLabel =
    source?.kind === "username"
      ? "Use another username"
      : "Choose another file";
  const fileChip = source && (
    <div className="import-file-chip">
      <span className="import-file-name">
        {source.kind === "file" ? source.file.name : source.username}
      </span>
      <span className="import-file-size">
        {source.kind === "file"
          ? formatSize(source.file.size)
          : `${serviceNames[source.service]} user`}
      </span>
      <button
        aria-label={source.kind === "file" ? "Remove file" : "Clear username"}
        className="import-file-remove"
        onClick={reset}
        type="button"
      >
        <X aria-hidden="true" size={18} />
      </button>
    </div>
  );

  return (
    <section className="browse-page import-page">
      <header className="page-header">
        <div>
          <PageTitle lead="Import your list" />
          <p className="page-subtitle">
            Bring your watch history into AniMatch. Nothing is added until you
            confirm.
          </p>
        </div>
      </header>
      <div className="import-top">
        {!summary && !completed && (
          <div className="import-sources">
            <form className="import-username" onSubmit={submitUsername}>
              <ServiceChoice legend="Which site is your list on?" {...choice} />
              <label className="field" htmlFor="import-username">
                <span>Import by username</span>
              </label>
              <p className="field-hint" id="import-username-hint">
                Works when your {site} list is public.
              </p>
              <div className="import-username-row">
                <input
                  aria-describedby="import-username-hint"
                  autoCapitalize="none"
                  autoComplete="off"
                  id="import-username"
                  maxLength={20}
                  onChange={(event) => setUsername(event.target.value)}
                  placeholder={`Your ${site} username`}
                  spellCheck={false}
                  value={username}
                />
                <button
                  className="primary-action"
                  disabled={mutation.isPending || !username.trim()}
                  type="submit"
                >
                  {mutation.isPending && source?.kind === "username"
                    ? "Fetching list…"
                    : "Find list"}
                </button>
              </div>
            </form>
            <div aria-hidden="true" className="auth-or import-or">
              or upload a MyAnimeList export file
            </div>
            <div
              aria-label="Choose a MyAnimeList export file"
              className={`import-drop-zone${dragging ? " is-dragging" : ""}`}
              onDragEnter={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragOver={(event) => event.preventDefault()}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setDragging(false);
                chooseFile(event.dataTransfer.files[0]);
              }}
            >
              <input
                accept={ACCEPTED_TYPES}
                aria-label="MyAnimeList export file"
                className="sr-only"
                id="mal-file"
                onChange={(event) => chooseFile(event.currentTarget.files?.[0])}
                ref={fileInput}
                type="file"
              />
              <span aria-hidden="true" className="import-drop-icon">
                <Upload size={40} strokeWidth={1.4} />
              </span>
              <p className="import-drop-title">
                Drop your MyAnimeList export file here
              </p>
              <p className="import-drop-description">
                Accepts .xml, .xml.gz or .gz files up to 5 MB.
              </p>
              <label
                className="secondary-action import-file-button"
                htmlFor="mal-file"
              >
                Choose a file
              </label>
            </div>
          </div>
        )}
        <aside className="import-guide" aria-labelledby="import-guide-title">
          <h2 className="import-heading" id="import-guide-title">
            Get your MyAnimeList export file
          </h2>
          <ol className="import-steps">
            <li>
              <span aria-hidden="true" className="import-step-marker">
                1
              </span>
              <div>
                <p className="import-step-title">Open MyAnimeList</p>
                <p className="muted">Sign in and go to your profile.</p>
              </div>
            </li>
            <li>
              <span aria-hidden="true" className="import-step-marker">
                2
              </span>
              <div>
                <p className="import-step-title">Choose Export My List</p>
                <p className="muted">
                  Pick Anime as the list type, then export.
                </p>
              </div>
            </li>
            <li>
              <span aria-hidden="true" className="import-step-marker">
                3
              </span>
              <div>
                <p className="import-step-title">Upload it here</p>
                <p className="muted">
                  Drop the file in the box, no need to unzip it.
                </p>
              </div>
            </li>
          </ol>
          <a
            className="secondary-action import-open-mal"
            href={MAL_EXPORT_URL}
            rel="noopener noreferrer"
            target="_blank"
          >
            Open MyAnimeList
          </a>
          <p className="import-mature-note muted">
            Imported 18+ titles stay hidden unless the 18+ toggle is on.
          </p>
        </aside>
      </div>
      <div className="import-below">
        {!completed && !summary && source?.kind === "file" && (
          <>
            {fileChip}
            <div className="import-actions">
              <button
                className="primary-action"
                disabled={mutation.isPending}
                onClick={() => void submit(true)}
                type="button"
              >
                {mutation.isPending ? "Checking file…" : "Preview import"}
              </button>
              <p className="muted">Nothing is added until you confirm.</p>
            </div>
          </>
        )}
        {!completed && summary && (
          <div aria-live="polite" className="import-preview">
            <div className="import-preview-head">
              <h2 className="import-heading">Import preview</h2>
              {fileChip}
            </div>
            <dl className="import-stats">
              <div>
                <dt>Total entries</dt>
                <dd>{summary.total_entries}</dd>
              </div>
              <div className="is-highlight">
                <dt>To import</dt>
                <dd>{summary.to_import}</dd>
              </div>
              <div>
                <dt>Already on your list (skipped)</dt>
                <dd>{summary.skipped_existing}</dd>
              </div>
              <div>
                <dt>Not in our catalog</dt>
                <dd>{summary.unmatched_count}</dd>
              </div>
            </dl>
            {summary.unmatched.length > 0 && (
              <details className="import-unmatched">
                <summary>Unmatched titles ({summary.unmatched_count})</summary>
                <ul>
                  {summary.unmatched.map((entry, index) => (
                    <li key={`${entry.title}-${index}`}>{entry.title}</li>
                  ))}
                </ul>
              </details>
            )}
            <div className="import-confirm">
              <button
                className="secondary-action"
                onClick={reset}
                type="button"
              >
                {resetLabel}
              </button>
              <div className="import-confirm-primary">
                <button
                  className="primary-action"
                  disabled={mutation.isPending}
                  onClick={() => void submit(false)}
                  type="button"
                >
                  {mutation.isPending
                    ? "Importing…"
                    : `Import ${summary.to_import} ${
                        summary.to_import === 1 ? "title" : "titles"
                      }`}
                </button>
                <p className="muted">Nothing is added until you confirm.</p>
              </div>
            </div>
          </div>
        )}
        {error && (
          <p
            aria-live="assertive"
            className="form-error import-error"
            role="alert"
          >
            {error}
          </p>
        )}
        {completed && summary && (
          <div aria-live="polite" className="import-complete">
            <h2 className="import-heading">Import complete</h2>
            <p className="muted">
              Added {summary.to_import} titles. {summary.skipped_existing}{" "}
              already on your list were skipped, and {summary.unmatched_count}{" "}
              were not found in our catalog.
            </p>
            <nav aria-label="After import" className="import-actions">
              <Link className="primary-action" to="/list">
                My list
              </Link>
              <Link className="secondary-action" to="/for-you">
                For you
              </Link>
              <button className="text-button" onClick={reset} type="button">
                {resetLabel}
              </button>
            </nav>
          </div>
        )}
      </div>
      {error && <span className="sr-only">{error}</span>}
    </section>
  );
}
