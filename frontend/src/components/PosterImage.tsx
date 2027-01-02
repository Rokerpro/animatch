import { useState, type CSSProperties } from "react";
import { ImageIcon } from "lucide-react";
import { smallCover } from "./formatMeta";

type PosterImageProps = {
  src: string | null | undefined;
  alt: string;
  color?: string | null;
  className?: string;
  /** Full-size art, for the few places where the cover is the focus. */
  large?: boolean;
};

export function PosterImage({
  src,
  alt,
  color,
  className = "",
  large,
}: PosterImageProps) {
  const [failed, setFailed] = useState<string[]>([]);
  const shown = [large ? src : smallCover(src), src].find(
    (url) => url && !failed.includes(url)
  );
  const fail = (url: string) => setFailed((urls) => [...urls, url]);
  // AniList's cover color tints the frame while the image loads.
  const style: CSSProperties | undefined = color
    ? { backgroundColor: `color-mix(in srgb, ${color} 22%, var(--surface))` }
    : undefined;

  return (
    <div
      className={`poster-art${shown ? " has-image" : ""} ${className}`.trim()}
      style={style}
    >
      {!shown && (
        <span aria-hidden="true" className="poster-art-placeholder">
          <ImageIcon size={24} strokeWidth={1.5} />
        </span>
      )}
      {!shown && (
        <span className="sr-only">
          {src ? "Image failed to load" : "Cover unavailable"}
        </span>
      )}
      {shown && (
        <img
          alt={alt}
          decoding="async"
          loading="lazy"
          onError={() => fail(shown)}
          src={shown}
          onLoad={(e) => {
            if ((e.target as HTMLImageElement).naturalWidth === 0) {
              fail(shown);
            }
          }}
        />
      )}
    </div>
  );
}
