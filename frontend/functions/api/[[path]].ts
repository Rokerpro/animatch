// Cloudflare Pages Function: same-origin /api proxy to the Render backend,
// so session and CSRF cookies stay first-party. Set API_ORIGIN in Pages env vars.
interface Ctx {
  request: Request;
  env: { API_ORIGIN?: string };
}

export const onRequest = async ({ request, env }: Ctx): Promise<Response> => {
  if (!env.API_ORIGIN)
    return new Response("API_ORIGIN is not set", { status: 500 });
  const url = new URL(request.url);
  const upstream = new Request(
    new URL(url.pathname + url.search, env.API_ORIGIN),
    request
  );
  // Overwrite (never append) so a caller cannot spoof the chain the backend walks.
  const ip = request.headers.get("CF-Connecting-IP");
  if (ip) upstream.headers.set("X-Forwarded-For", ip);
  return fetch(upstream);
};
