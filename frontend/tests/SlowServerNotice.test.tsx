import { act, render, screen } from "@testing-library/react";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../src/api/client";
import { SlowServerNotice } from "../src/components/SlowServerNotice";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("explains a slow server and goes away when it answers", async () => {
  vi.useFakeTimers();
  let answer: (value: string) => void = () => {};
  function Loader() {
    useQuery({
      queryKey: ["x"],
      queryFn: () => new Promise<string>((resolve) => (answer = resolve)),
    });
    return null;
  }
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Loader />
      <SlowServerNotice />
    </QueryClientProvider>
  );
  await act(() => vi.advanceTimersByTimeAsync(4_000));
  expect(screen.queryByText(/waking up/)).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  expect(screen.getByText(/waking up/)).toBeInTheDocument();
  await act(async () => {
    answer("ok");
    await vi.advanceTimersByTimeAsync(100);
  });
  expect(screen.queryByText(/waking up/)).toBeNull();
});

it("waits for a server that needs a minute to wake", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    (_: string, init: RequestInit) =>
      new Promise((resolve, reject) => {
        init.signal?.addEventListener("abort", () =>
          reject(new Error("abort"))
        );
        setTimeout(() => resolve(new Response('{"google":false}')), 60_000);
      })
  );
  const result = api.providers();
  await vi.advanceTimersByTimeAsync(60_000);
  await expect(result).resolves.toEqual({ google: false });
});
