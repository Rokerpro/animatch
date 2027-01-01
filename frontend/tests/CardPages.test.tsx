import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../src/api/client";
import type { SavedCard } from "../src/api/types";
import { ToastProvider } from "../src/components/ToastProvider";
import { CompatPage, TasteCardPage } from "../src/pages/CardPages";

vi.mock("../src/auth/useAuth", () => ({
  useAuth: () => ({ user: null, mature: false }),
}));

const pick = {
  id: 3,
  title: "Hidden Gem",
  coverImage: "https://img.test/3.jpg",
};
const card: SavedCard = {
  slug: "abc",
  kind: "card",
  createdAt: "2026-12-22T00:00:00Z",
  compat: null,
  card: {
    username: "alice",
    archetype: "The Overthinker",
    tagline: "Here for mystery.",
    roast: "You paused to take notes.",
    topGenres: ["Mystery"],
    topTags: ["Detective"],
    ratedCount: 42,
    unusualOpinion: {
      anime: { id: 9, title: "Odd One" },
      rating: 10,
      average: 61,
    },
    picks: [pick],
  },
};
const compat: SavedCard = {
  slug: "xyz",
  kind: "compat",
  createdAt: "2026-12-22T00:00:00Z",
  card: null,
  compat: {
    usernameA: "alice",
    usernameB: "bob",
    match: 64,
    summary: "Plenty of common ground.",
    sharedCount: 8,
    sharedFavorites: [],
    disagreement: {
      anime: { id: 9, title: "Odd One" },
      ratingA: 10,
      ratingB: 3,
    },
    watchTogether: [pick],
  },
};

function renderAt(path: string) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/card/:slug?" element={<TasteCardPage />} />
            <Route path="/match/:slug?" element={<CompatPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

function site(legend: string, name: string) {
  return within(screen.getByRole("group", { name: legend })).getByRole(
    "radio",
    { name }
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(api, "features").mockResolvedValue({
    natural_language: false,
    mal_username_import: true,
  });
});

describe("card pages", () => {
  it("makes a card from a username and shows it", async () => {
    const create = vi.spyOn(api, "createCard").mockResolvedValue(card);
    vi.spyOn(api, "savedCard").mockResolvedValue(card);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    renderAt("/card");
    fireEvent.change(screen.getByLabelText("Username"), {
      target: { value: "alice" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Get your card" }));
    expect(await screen.findByText("The Overthinker")).toBeInTheDocument();
    expect(create.mock.calls[0]?.[0]).toEqual({
      username: "alice",
      service: "mal",
    });
    expect(screen.getByText("Hidden Gem")).toBeInTheDocument();
    expect(screen.getByText(/The average is 6\.1/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Compare with a friend" })
    ).toHaveAttribute("href", "/match?a=alice&service=mal");

    fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
    expect(await screen.findByText("Link copied")).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(
      expect.stringMatching(/^http.*\/api\/cards\/abc\/share$/)
    );
  });

  it("deletes a card only after confirming", async () => {
    vi.spyOn(api, "savedCard").mockResolvedValue(card);
    const remove = vi.spyOn(api, "deleteCard").mockResolvedValue(undefined);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/card/abc");
    const button = await screen.findByRole("button", { name: "Delete card" });
    fireEvent.click(button);
    expect(remove).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    fireEvent.click(button);
    expect(await screen.findByText("Card deleted")).toBeInTheDocument();
    expect(remove).toHaveBeenCalledWith("abc");
  });

  it("shows why a list could not be used", async () => {
    vi.spyOn(api, "createCard").mockRejectedValue(
      new ApiError("This MyAnimeList list is private.", 400)
    );
    renderAt("/card");
    fireEvent.change(screen.getByLabelText("Username"), {
      target: { value: "alice" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Get your card" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("private");
  });

  it("prefills the first name and site and compares two lists", async () => {
    const create = vi.spyOn(api, "createCompat").mockResolvedValue(compat);
    vi.spyOn(api, "savedCard").mockResolvedValue(compat);
    renderAt("/match?a=alice&service=anilist");
    expect(screen.getByLabelText("First username")).toHaveValue("alice");
    expect(site("First person’s site", "AniList")).toBeChecked();
    expect(site("Second person’s site", "MyAnimeList")).toBeChecked();
    fireEvent.change(screen.getByLabelText("Second username"), {
      target: { value: "bob" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Check compatibility" })
    );
    expect(await screen.findByText("64% match")).toBeInTheDocument();
    expect(create.mock.calls[0]?.[0]).toEqual({
      a: "alice",
      b: "bob",
      a_service: "anilist",
      b_service: "mal",
    });
    expect(screen.getByText("Watch together")).toBeInTheDocument();
  });

  it("offers a fresh start when the link is unknown or the wrong kind", async () => {
    vi.spyOn(api, "savedCard").mockResolvedValue(compat);
    renderAt("/card/xyz");
    expect(await screen.findByText("Card not found")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Make a new one" })
    ).toHaveAttribute("href", "/card");
  });

  it("sends the chosen site and keeps the typed name when it changes", async () => {
    const create = vi.spyOn(api, "createCard").mockResolvedValue({
      ...card,
      card: card.card && { ...card.card, service: "anilist" },
    });
    renderAt("/card");
    const input = screen.getByLabelText("Username");
    expect(input).toHaveAttribute("placeholder", "MyAnimeList username");
    fireEvent.change(input, { target: { value: "alice" } });
    fireEvent.click(screen.getByRole("radio", { name: "AniList" }));
    expect(input).toHaveValue("alice");
    expect(input).toHaveAttribute("placeholder", "AniList username");
    fireEvent.click(screen.getByRole("button", { name: "Get your card" }));
    expect(
      await screen.findByRole("link", { name: "Compare with a friend" })
    ).toHaveAttribute("href", "/match?a=alice&service=anilist");
    expect(create.mock.calls[0]?.[0]).toEqual({
      username: "alice",
      service: "anilist",
    });
  });

  it("treats an unknown site in the link as MyAnimeList", () => {
    renderAt("/match?a=alice&service=other");
    expect(site("First person’s site", "MyAnimeList")).toBeChecked();
  });

  it("uses AniList without a choice when MyAnimeList is off", async () => {
    vi.spyOn(api, "features").mockResolvedValue({
      natural_language: false,
      mal_username_import: false,
    });
    const create = vi.spyOn(api, "createCompat").mockResolvedValue(compat);
    renderAt("/match?a=alice&service=mal");
    await waitFor(() => expect(screen.queryByRole("radio")).toBeNull());
    fireEvent.change(screen.getByLabelText("Second username"), {
      target: { value: "bob" },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Check compatibility" })
    );
    expect(await screen.findByText("64% match")).toBeInTheDocument();
    expect(create.mock.calls[0]?.[0]).toEqual({
      a: "alice",
      b: "bob",
      a_service: "anilist",
      b_service: "anilist",
    });
  });
});
