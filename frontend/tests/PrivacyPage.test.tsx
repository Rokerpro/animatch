import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { App } from "../src/App";

beforeEach(() => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response('{"detail":"Not signed in"}', { status: 401 })
  );
});

function open(path: string) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

it("serves the privacy page and links it from the footer", () => {
  open("/privacy");
  expect(screen.getByRole("heading", { name: "Privacy" })).toBeInTheDocument();
  expect(screen.getByText("Last updated 1 January 2027")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "GitHub issues" })).toHaveAttribute(
    "href",
    "https://github.com/Rokerpro/animatch/issues"
  );
  expect(document.body.textContent).not.toMatch(/\S+@\S+\.\S+/);
  expect(
    within(screen.getByRole("contentinfo")).getByRole("link", {
      name: "Privacy",
    })
  ).toHaveAttribute("href", "/privacy");
});

it("links the privacy page from the register form", async () => {
  open("/register");
  expect(
    await screen.findByRole("link", { name: "what we store about you" })
  ).toHaveAttribute("href", "/privacy");
});
