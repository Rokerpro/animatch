import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../src/api/client";
import { SimilarAnimePage } from "../src/pages/SimilarAnimePage";

vi.mock("../src/auth/useAuth", () => ({
  useAuth: () => ({ mature: false, user: null }),
}));

const titles: Record<number, string> = { 1: "Frieren", 2: "Mushi-shi" };
const start = vi.spyOn(api, "startRecommendations");
const similar = vi.spyOn(api, "similar");

function Location() {
  return <output data-testid="search">{useLocation().search}</output>;
}

function open(url: string) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/similar/:id" element={<SimilarAnimePage />} />
        </Routes>
        <Location />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("blending two titles", () => {
  beforeEach(() => {
    start
      .mockReset()
      .mockResolvedValue([
        { id: 5, title: "Fits Both", similarity: 0.5, reason: "" },
      ] as never);
    similar.mockReset().mockResolvedValue([]);
    vi.spyOn(api, "detail").mockImplementation(async (id) => {
      if (!titles[id]) throw new ApiError("hidden", 404);
      return { id, title: titles[id] } as never;
    });
    vi.spyOn(api, "anime").mockResolvedValue({
      items: [{ id: 2, title: "Mushi-shi" }],
    } as never);
  });

  it("adds a second title, keeps the pair in the URL and can remove it", async () => {
    open("/similar/1");
    const input = await screen.findByRole("combobox", {
      name: "Second title to blend with",
    });
    expect(start).not.toHaveBeenCalled();
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "mushi" } });
    fireEvent.click(await screen.findByRole("option", { name: /Mushi-shi/ }));

    expect(
      await screen.findByRole("heading", {
        name: "Anime like Frieren and Mushi-shi",
      })
    ).toBeInTheDocument();
    expect(screen.getByTestId("search")).toHaveTextContent("?with=2");
    expect(document.title).toBe("Anime like Frieren and Mushi-shi - AniMatch");
    expect(await screen.findByText("Fits Both")).toBeInTheDocument();
    expect(start).toHaveBeenCalledWith([1, 2], false, true);

    fireEvent.click(
      screen.getByRole("button", { name: "Remove second title" })
    );
    await waitFor(() =>
      expect(screen.getByTestId("search")).toBeEmptyDOMElement()
    );
  });

  it("opens a shared pair without loading single-title matches", async () => {
    start.mockResolvedValue([]);
    open("/similar/1?with=2");
    expect(
      await screen.findByText("No anime fits both Frieren and Mushi-shi.")
    ).toBeInTheDocument();
    expect(similar).not.toHaveBeenCalled();
  });

  it("treats the same title twice as one title", async () => {
    open("/similar/1?with=1");
    expect(
      await screen.findByText("No similar anime found for Frieren.")
    ).toBeInTheDocument();
    expect(start).not.toHaveBeenCalled();
  });

  it("explains an unknown or hidden second title", async () => {
    open("/similar/1?with=99");
    expect(
      await screen.findByText("The second title is not available")
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Remove second title" })
    ).toBeInTheDocument();
  });
});
