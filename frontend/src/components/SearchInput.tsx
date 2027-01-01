import { useEffect, useState, type FormEvent } from "react";
import { Search } from "lucide-react";
import { useLocation, useNavigate, type Location } from "react-router-dom";

const DEBOUNCE_MS = 300;

/** The page's URL for a search, keeping its other filters but not its page. */
function searchUrl(path: string, location: Location, query: string): string {
  const params = new URLSearchParams(
    location.pathname === path ? location.search : ""
  );
  if (query) params.set("q", query);
  else params.delete("q");
  params.delete("page");

  const search = params.toString();
  return `${path}${search ? `?${search}` : ""}`;
}

export function SearchInput({
  path = "/browse",
  formLabel = "Search anime",
  label = "Search titles",
  placeholder = "Search by title",
}: {
  path?: string;
  formLabel?: string;
  label?: string;
  placeholder?: string;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const currentQuery = new URLSearchParams(location.search).get("q") ?? "";
  const [value, setValue] = useState(currentQuery);

  useEffect(() => {
    // Keep a space typed between words: the URL holds the trimmed query.
    setValue((typed) =>
      typed.trim() === currentQuery.trim() ? typed : currentQuery
    );
  }, [currentQuery]);

  useEffect(() => {
    const query = value.trim();
    if (query === currentQuery.trim()) return;

    const timer = window.setTimeout(
      () => navigate(searchUrl(path, location, query), { replace: true }),
      DEBOUNCE_MS
    );

    return () => window.clearTimeout(timer);
  }, [currentQuery, location, navigate, path, value]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    navigate(searchUrl(path, location, value.trim()));
  }

  return (
    <form
      className="title-search input-with-icon"
      role="search"
      onSubmit={handleSubmit}
      aria-label={formLabel}
    >
      <Search aria-hidden="true" size={20} strokeWidth={1.8} />
      <input
        aria-label={label}
        autoComplete="off"
        maxLength={200}
        name="q"
        onChange={(event) => setValue(event.currentTarget.value)}
        placeholder={placeholder}
        type="search"
        value={value}
      />
    </form>
  );
}
