// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { onRequest } from "../functions/sitemap.xml";

afterEach(() => vi.unstubAllGlobals());

it("serves the backend's sitemap at the site root", async () => {
  const xml = new Response("<urlset/>", {
    headers: {
      "Content-Type": "application/xml",
      "Cache-Control": "public, max-age=3600",
    },
  });
  const fetchMock = vi.fn().mockResolvedValue(xml);
  vi.stubGlobal("fetch", fetchMock);
  const response = await onRequest({
    request: new Request("https://animatch.test/sitemap.xml"),
    env: { API_ORIGIN: "https://api.test" },
  });
  expect(fetchMock.mock.calls[0][0].url).toBe(
    "https://api.test/api/sitemap.xml"
  );
  expect(response.headers.get("Content-Type")).toBe("application/xml");
  expect(response.headers.get("Cache-Control")).toBe("public, max-age=3600");
});
