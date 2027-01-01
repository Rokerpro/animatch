import { forwardRef } from "react";
import { useDocumentTitle } from "../hooks/useDocumentTitle";

/**
 * Two-tone page heading: the lead words in paper white, the final words in
 * accent. Screen readers get one continuous heading, and the browser tab takes
 * the same words.
 */
export const PageTitle = forwardRef<
  HTMLHeadingElement,
  {
    lead: string;
    accent?: string;
    className?: string;
    focusable?: boolean;
  }
>(function PageTitle({ lead, accent, className = "", focusable }, ref) {
  useDocumentTitle(accent ? `${lead} ${accent}` : lead);
  return (
    <h1
      className={`page-title ${className}`.trim()}
      ref={ref}
      tabIndex={focusable ? -1 : undefined}
    >
      {lead}
      {accent && (
        <>
          {" "}
          <span className="accent">{accent}</span>
        </>
      )}
    </h1>
  );
});
