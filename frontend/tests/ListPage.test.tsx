import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../src/api/client";
import { useAuth } from "../src/auth/useAuth";
import { ToastProvider } from "../src/components/ToastProvider";
import type { ListResponse } from "../src/api/types";
import { upcomingText } from "../src/components/formatMeta";
import { ListPage } from "../src/pages/ListPage";

vi.mock("../src/auth/useAuth", () => ({ useAuth: vi.fn() }));
const user = {
  id: 1,
  email: "a@example.com",
  display_name: "A",
  show_mature: true,
  created_at: "today",
};
function response(total = 0, lastPage = 1, withItem = false): ListResponse {
  return {
    items: withItem
      ? [
          {
            id: 5,
            animeId: 7,
            anime: {
              id: 7,
              title: "Example",
              coverImage: "https://img.test/7.jpg",
              format: "TV",
              year: 2024,
              episodes: 12,
            },
            status: "planning" as const,
            rating: null,
            progress: 0,
            source: "manual" as const,
            addedAt: "today",
            updatedAt: "today",
          },
        ]
      : [],
    pageInfo: {
      total,
      currentPage: 1,
      lastPage,
      perPage: 24,
      hasNextPage: lastPage > 1,
    },
  };
}
function renderPage(initial = "/list") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/list" element={<ListPage />} />
            <Route path="/login" element={<p>Login screen</p>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(api, "list").mockResolvedValue(response());
  vi.spyOn(api, "upcomingEpisodes").mockResolvedValue([]);
  vi.spyOn(api, "listStats").mockResolvedValue({
    total: 49,
    byStatus: {
      planning: 20,
      watching: 4,
      completed: 22,
      dropped: 1,
      on_hold: 2,
    },
    ratedCount: 10,
    meanRating: 7.5,
  });
  vi.mocked(useAuth).mockReturnValue({
    user,
    mature: true,
    authLoading: false,
    refresh: vi.fn(),
    setMature: vi.fn(),
    signOut: vi.fn(),
  });
});

describe("My list page", () => {
  it("redirects signed-out visitors to login without rendering list content", async () => {
    vi.mocked(useAuth).mockReturnValue({
      user: null,
      mature: false,
      authLoading: false,
      refresh: vi.fn(),
      setMature: vi.fn(),
      signOut: vi.fn(),
    });
    renderPage();
    expect(await screen.findByText("Login screen")).toBeInTheDocument();
    expect(api.list).not.toHaveBeenCalled();
  });

  it("shows the empty state, quiz link, and includes the mature setting in list requests", async () => {
    vi.spyOn(api, "list").mockResolvedValue(response());
    renderPage();
    expect(await screen.findByText(/Your list is empty/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Take the quiz" })).toHaveAttribute(
      "href",
      "/quiz"
    );
    expect(
      screen
        .getAllByRole("link", { name: "Import your list" })
        .every((link) => link.getAttribute("href") === "/import")
    ).toBe(true);
    expect(api.list).toHaveBeenCalledWith({
      status: undefined,
      sort: "updated",
      page: 1,
      pageSize: 24,
      includeMature: true,
    });
  });

  it("supports keyboard status tabs, sorting, numbered pagination, and total count", async () => {
    vi.spyOn(api, "list").mockResolvedValue(response(49, 3, true));
    renderPage("/list?page=2");
    expect(
      await screen.findByText(
        "49 titles. Track episodes, rate what you finish."
      )
    ).toBeInTheDocument();
    expect(await screen.findByText("22")).toHaveClass("list-tab-count");
    expect(screen.getByRole("list", { name: "Your titles" })).toHaveTextContent(
      "TV, 2024, 12 episodes"
    );
    const row = screen.getByRole("list", { name: "Your titles" });
    expect(row).toContainElement(
      screen.getByRole("button", {
        name: "Change list status for Example, Planning",
      })
    );
    expect(row).toHaveTextContent("Not rated");
    expect(api.list).toHaveBeenCalledWith({
      status: undefined,
      sort: "updated",
      page: 2,
      pageSize: 24,
      includeMature: true,
    });

    const allTab = screen.getByRole("tab", { name: "All" });
    allTab.focus();
    fireEvent.keyDown(allTab, { key: "ArrowRight" });
    await waitFor(() =>
      expect(api.list).toHaveBeenLastCalledWith({
        status: "planning",
        sort: "updated",
        page: 1,
        pageSize: 24,
        includeMature: true,
      })
    );
    expect(screen.getByRole("tab", { name: "Planning" })).toHaveFocus();

    fireEvent.change(screen.getByRole("combobox", { name: "Sort list" }), {
      target: { value: "rating" },
    });
    await waitFor(() =>
      expect(api.list).toHaveBeenLastCalledWith({
        status: "planning",
        sort: "rating",
        page: 1,
        pageSize: 24,
        includeMature: true,
      })
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(api.list).toHaveBeenLastCalledWith({
        status: "planning",
        sort: "rating",
        page: 2,
        pageSize: 24,
        includeMature: true,
      })
    );
  });
});

describe("list export", () => {
  it("links JSON and MAL exports with the mature setting", async () => {
    vi.mocked(api.list).mockResolvedValue(response(1, 1, true));
    renderPage();
    expect(
      await screen.findByRole("link", { name: "Export JSON" })
    ).toHaveAttribute(
      "href",
      "/api/list/export?format=json&includeMature=true"
    );
    expect(
      screen.getByRole("link", { name: "Export for MyAnimeList" })
    ).toHaveAttribute("href", "/api/list/export?format=xml&includeMature=true");
  });
});

describe("episode progress", () => {
  it("steps progress up through the list API and stops at the episode count", async () => {
    const page = response(1, 1, true);
    page.items[0] = {
      ...page.items[0],
      status: "watching",
      progress: 11,
      anime: { ...page.items[0].anime, episodes: 12 },
    };
    vi.mocked(api.list).mockResolvedValue(page);
    const update = vi
      .spyOn(api, "updateListEntry")
      .mockResolvedValue({ ...page.items[0], progress: 12 });
    renderPage();
    const plus = await screen.findByRole("button", {
      name: "One more episode watched of Example",
    });
    expect(screen.getByText("11 / 12")).toBeInTheDocument();
    vi.mocked(api.list).mockResolvedValue({
      ...page,
      items: [{ ...page.items[0], progress: 12 }],
    });
    fireEvent.click(plus);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(7, { progress: 12 })
    );
    expect(await screen.findByText("12 / 12")).toBeInTheDocument();
    await waitFor(() => expect(plus).toBeDisabled());
  });

  it("jumps the counter to every episode when a title is completed", async () => {
    const page = response(1, 1, true);
    page.items[0] = {
      ...page.items[0],
      status: "watching",
      progress: 3,
      anime: { ...page.items[0].anime, episodes: 12 },
    };
    vi.mocked(api.list).mockResolvedValue(page);
    // Left pending so only the optimistic update is on screen.
    const update = vi
      .spyOn(api, "updateListEntry")
      .mockReturnValue(new Promise(() => {}));
    renderPage();
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Change list status for Example, Watching",
      })
    );
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Completed/ }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(7, { status: "completed" })
    );
    expect(await screen.findByText("12 / 12")).toBeInTheDocument();
  });

  it("hides the progress control for planned titles", async () => {
    vi.mocked(api.list).mockResolvedValue(response(1, 1, true));
    renderPage();
    await screen.findByText("Example", { selector: "a" });
    expect(
      screen.queryByRole("button", { name: /episode watched/ })
    ).not.toBeInTheDocument();
  });

  it("shows when the next episode airs, only on titles being watched", async () => {
    const page = response(2, 1, true);
    const [planned] = page.items;
    page.items.push({
      ...planned,
      id: 6,
      animeId: 8,
      anime: { ...planned.anime, id: 8, title: "Airing" },
      status: "watching",
    });
    vi.mocked(api.list).mockResolvedValue(page);
    const airingAt = new Date(Date.now() + 50 * 3_600_000).toISOString();
    vi.mocked(api.upcomingEpisodes).mockResolvedValue([
      { animeId: 7, episode: 1, airingAt },
      { animeId: 8, episode: 5, airingAt },
    ]);
    renderPage();
    expect(await screen.findByText("Episode 5 in 2 days")).toBeInTheDocument();
    expect(screen.queryByText(/Episode 1 /)).not.toBeInTheDocument();
  });

  it("still shows the list when the schedule cannot be loaded", async () => {
    vi.mocked(api.list).mockResolvedValue(response(1, 1, true));
    vi.mocked(api.upcomingEpisodes).mockRejectedValue(new Error("down"));
    renderPage();
    expect(
      await screen.findByText("Example", { selector: "a" })
    ).toBeInTheDocument();
  });

  it.each([
    [0.5, "within the hour"],
    [1, "in 1 hour"],
    [23, "in 23 hours"],
    [24, "in 1 day"],
    [24 * 14, "in 14 days"],
    [24 * 20, "on 21 January"],
  ])("words an episode %s hours away", (hours, when) => {
    const now = Date.UTC(2027, 0, 1, 12);
    const airingAt = new Date(now + hours * 3_600_000).toISOString();
    expect(upcomingText(5, airingAt, now)).toBe(`Episode 5 ${when}`);
  });
});

describe("list search", () => {
  it("searches from the first page, keeps filters and focus, and can be cleared", async () => {
    vi.mocked(api.list).mockImplementation(async (params) =>
      params.q ? response() : response(49, 3, true)
    );
    renderPage("/list?status=planning&sort=title&page=2");
    await screen.findByText("Example", { selector: "a" });

    const input = screen.getByRole("searchbox", { name: "Search your titles" });
    input.focus();
    fireEvent.change(input, { target: { value: "naruto " } });
    expect(
      await screen.findByText("No titles in Planning match “naruto”.")
    ).toBeInTheDocument();
    expect(api.list).toHaveBeenLastCalledWith({
      q: "naruto",
      status: "planning",
      sort: "title",
      page: 1,
      pageSize: 24,
      includeMature: true,
    });
    expect(input).toHaveFocus();
    expect(input).toHaveValue("naruto ");
    expect(screen.queryByText(/Take the quiz/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(
      await screen.findByText("Example", { selector: "a" })
    ).toBeInTheDocument();
    expect(input).toHaveFocus();
    expect(input).toHaveValue("");
  });

  it("keeps the current rows while a search loads and the field when it fails", async () => {
    let fail: (error: Error) => void = () => {};
    vi.mocked(api.list).mockImplementation((params) =>
      params.q
        ? new Promise((_, reject) => {
            fail = reject;
          })
        : Promise.resolve(response(1, 1, true))
    );
    renderPage();
    await screen.findByText("Example", { selector: "a" });
    const input = screen.getByRole("searchbox", { name: "Search your titles" });
    input.focus();
    fireEvent.change(input, { target: { value: "exa" } });
    await waitFor(() =>
      expect(api.list).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: "exa" })
      )
    );
    expect(screen.getByText("Example", { selector: "a" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading anime")).not.toBeInTheDocument();

    fail(new Error("Server is down"));
    expect(await screen.findByText("Server is down")).toBeInTheDocument();
    expect(input).toHaveFocus();
  });
});

describe("pick one for me", () => {
  const pick = (id: number) => ({
    id,
    title: `Pick ${id}`,
    reason: `Reason ${id}`,
  });

  it("shows a pick, asks for unseen ones, starts over, and returns focus on close", async () => {
    const planningPick = vi
      .spyOn(api, "planningPick")
      .mockResolvedValueOnce(pick(1))
      .mockResolvedValueOnce(pick(2))
      .mockResolvedValueOnce(pick(1))
      .mockResolvedValueOnce(pick(2));
    renderPage();
    const open = await screen.findByRole("button", { name: "Pick one for me" });
    fireEvent.click(open);

    const panel = screen.getByRole("region", { name: "Picked from Planning" });
    expect(panel).toHaveFocus();
    const title = await screen.findByRole("link", { name: "Pick 1" });
    expect(title).toHaveAttribute("href", "/anime/1");
    expect(title.closest("[aria-live=polite]")).toHaveTextContent("Reason 1");
    expect(planningPick).toHaveBeenLastCalledWith([], true);

    for (const [next, seen] of [
      [2, [1]],
      [1, [1, 2]],
      [2, [1]],
    ] as const) {
      fireEvent.click(
        await screen.findByRole("button", { name: "Pick another" })
      );
      await screen.findByRole("link", { name: `Pick ${next}` });
      expect(planningPick).toHaveBeenLastCalledWith(seen, true);
    }

    fireEvent.click(screen.getByRole("button", { name: "Close pick" }));
    expect(panel).not.toBeInTheDocument();
    expect(open).toHaveFocus();
  });

  it("explains an error, an empty result, and a single planned title", async () => {
    vi.spyOn(api, "planningPick")
      .mockRejectedValueOnce(new Error("Server is down"))
      .mockResolvedValueOnce(null)
      .mockResolvedValue(pick(1));
    renderPage();
    fireEvent.click(
      await screen.findByRole("button", { name: "Pick one for me" })
    );
    expect(await screen.findByText("Server is down")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByText(/Nothing to pick right now/)
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Pick another" })
    );
    expect(
      await screen.findByText("This is the only planned title ready to pick.")
    ).toBeInTheDocument();
  });

  it("is not offered without planned titles", async () => {
    vi.mocked(api.listStats).mockResolvedValue({
      total: 1,
      byStatus: { planning: 0, completed: 1 },
      ratedCount: 0,
      meanRating: null,
    } as Awaited<ReturnType<typeof api.listStats>>);
    renderPage();
    await screen.findByText(/^1 title\./);
    expect(
      screen.queryByRole("button", { name: "Pick one for me" })
    ).not.toBeInTheDocument();
  });
});
