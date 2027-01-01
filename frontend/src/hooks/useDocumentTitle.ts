import { useEffect } from "react";

// The title index.html shipped with, used wherever a page has none of its own.
const SITE_TITLE = document.title;

/** Names the browser tab after the page, and gives the name back on leaving. */
export function useDocumentTitle(title?: string) {
  useEffect(() => {
    document.title = title ? `${title} - AniMatch` : SITE_TITLE;
    return () => {
      document.title = SITE_TITLE;
    };
  }, [title]);
}
