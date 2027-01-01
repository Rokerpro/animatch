// Cloudflare Pages Function: link previews for title pages. Chat apps and search
// engines read the HTML without running the app, so fill in the tags for them.
interface Element {
  setAttribute(name: string, value: string): void;
  setInnerContent(content: string): void;
  append(content: string, options: { html: boolean }): void;
}
declare const HTMLRewriter: new () => {
  on(
    selector: string,
    handlers: { element(element: Element): void }
  ): InstanceType<typeof HTMLRewriter>;
  transform(response: Response): Response;
};
interface Ctx {
  request: Request;
  env: { API_ORIGIN?: string };
  params: { id: string };
  next: () => Promise<Response>;
}
interface Anime {
  title: string;
  synopsis?: string | null;
  coverImage?: string | null;
}

const CRAWLERS =
  /bot|crawler|spider|facebookexternalhit|whatsapp|preview|mastodon|embedly|iframely|vkshare/i;
const MAX_DESCRIPTION = 200;

async function fetchAnime({
  request,
  env,
  params,
}: Ctx): Promise<Anime | null> {
  const headers = new Headers();
  const ip = request.headers.get("CF-Connecting-IP");
  if (ip) headers.set("X-Forwarded-For", ip);
  try {
    // No includeMature: the server answers 404 for mature titles, so they get
    // the site's own preview.
    // shortcut: a sleeping backend misses this timeout and the link gets the
    // site's own preview, cache titles at the edge if that happens often.
    const response = await fetch(
      new URL(`/api/anime/${params.id}`, env.API_ORIGIN),
      { headers, signal: AbortSignal.timeout(8000) }
    );
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

function shorten(text: string): string {
  const flat = text.replace(/\s+/g, " ").trim();
  if (flat.length <= MAX_DESCRIPTION) return flat;
  return `${flat.slice(0, MAX_DESCRIPTION).replace(/\s+\S*$/, "")}...`;
}

export const onRequest = async (ctx: Ctx): Promise<Response> => {
  const { request, env, params, next } = ctx;
  const page = await next();
  // Visitors skip the lookup: the app sets its own title, and a slow backend
  // must not hold up the page.
  if (
    !env.API_ORIGIN ||
    !/^\d+$/.test(params.id) ||
    !CRAWLERS.test(request.headers.get("User-Agent") ?? "")
  )
    return page;
  const anime = await fetchAnime(ctx);
  if (!anime) return page;

  const content = (value: string) => ({
    element: (element: Element) => element.setAttribute("content", value),
  });
  const rewriter = new HTMLRewriter()
    .on("title", {
      element: (element) =>
        element.setInnerContent(`${anime.title} - AniMatch`),
    })
    .on('meta[property="og:title"]', content(anime.title));
  if (anime.synopsis) {
    const description = content(shorten(anime.synopsis));
    rewriter
      .on('meta[name="description"]', description)
      .on('meta[property="og:description"]', description);
  }
  const { coverImage } = anime;
  if (coverImage)
    rewriter.on("head", {
      element: (element) =>
        element.append(
          `<meta property="og:image" content="${coverImage.replace(/&/g, "&amp;").replace(/"/g, "&quot;")}" />`,
          { html: true }
        ),
    });
  const preview = new Response(page.body, page);
  // The ETag belongs to the untouched index.html, which every title shares.
  preview.headers.delete("ETag");
  return rewriter.transform(preview);
};
