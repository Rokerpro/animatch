import { readFileSync } from "node:fs";
import { render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { onRequest } from "../functions/anime/[id]";
import { PageTitle } from "../src/components/PageTitle";

const html = readFileSync("index.html", "utf8");

/** Stands in for Cloudflare's rewriter, applied to the real index.html. */
class FakeRewriter {
  rules: [string, { element(element: unknown): void }][] = [];
  on(selector: string, handlers: { element(element: unknown): void }) {
    this.rules.push([selector, handlers]);
    return this;
  }
  transform(response: Response) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    for (const [selector, { element }] of this.rules)
      doc.querySelectorAll(selector).forEach((node) =>
        element({
          setAttribute: (name: string, value: string) =>
            node.setAttribute(name, value),
          setInnerContent: (text: string) => (node.textContent = text),
          append: (markup: string) =>
            node.insertAdjacentHTML("beforeend", markup),
        })
      );
    return new Response(doc.documentElement.outerHTML, response);
  }
}

const fetchMock = vi.fn();

async function open(userAgent: string, id = "1") {
  const response = await onRequest({
    request: new Request(`https://animatch.test/anime/${id}`, {
      headers: { "User-Agent": userAgent, "CF-Connecting-IP": "203.0.113.9" },
    }),
    env: { API_ORIGIN: "https://api.test" },
    params: { id },
    next: async () => new Response(html, { headers: { ETag: '"index"' } }),
  });
  const body = await response.text();
  const doc = new DOMParser().parseFromString(body, "text/html");
  const meta = (name: string) =>
    doc
      .querySelector(`meta[property="${name}"], meta[name="${name}"]`)
      ?.getAttribute("content");
  return { response, body, doc, meta };
}

describe("link previews", () => {
  beforeEach(() => {
    vi.stubGlobal("HTMLRewriter", FakeRewriter);
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockReset();
  });

  it("describes the title to a crawler", async () => {
    fetchMock.mockResolvedValue(
      Response.json({
        title: 'Say "I love you" & more',
        synopsis: `First line.\n\n${"word ".repeat(80)}`,
        coverImage: 'https://img.test/a.jpg?a=1&b="2"',
      })
    );
    const { response, doc, meta } = await open("Discordbot/2.0");
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("https://api.test/api/anime/1");
    expect(init.headers.get("X-Forwarded-For")).toBe("203.0.113.9");
    expect(doc.title).toBe('Say "I love you" & more - AniMatch');
    expect(meta("og:title")).toBe('Say "I love you" & more');
    expect(meta("og:image")).toBe('https://img.test/a.jpg?a=1&b="2"');
    expect(meta("og:description")).toMatch(/^First line\. word .*word\.\.\.$/);
    expect(meta("og:description")!.length).toBeLessThanOrEqual(203);
    expect(meta("description")).toBe(meta("og:description"));
    expect(response.headers.get("ETag")).toBeNull();
  });

  it("serves visitors and odd ids without asking the backend", async () => {
    expect((await open("Mozilla/5.0 Firefox/140.0")).body).toBe(html);
    expect((await open("Discordbot/2.0", "1%2F..%2Fme")).body).toBe(html);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("falls back to the site preview for hidden titles and a sleeping backend", async () => {
    fetchMock.mockResolvedValueOnce(new Response("{}", { status: 404 }));
    expect((await open("Twitterbot/1.0")).body).toBe(html);
    fetchMock.mockRejectedValueOnce(new DOMException("slow", "TimeoutError"));
    expect((await open("Twitterbot/1.0")).body).toBe(html);
  });
});

it("names the tab after the page heading and restores it on leaving", () => {
  const before = document.title;
  const page = render(<PageTitle lead="For" accent="You" />);
  expect(document.title).toBe("For You - AniMatch");
  page.unmount();
  expect(document.title).toBe(before);
});
