// Cloudflare Pages Function: the backend builds the sitemap from the catalog, and
// search engines expect it at the site root.
import { onRequest as proxy } from "./api/[[path]]";

export const onRequest = ({ request, env }: Parameters<typeof proxy>[0]) =>
  proxy({
    request: new Request(new URL("/api/sitemap.xml", request.url), request),
    env,
  });
