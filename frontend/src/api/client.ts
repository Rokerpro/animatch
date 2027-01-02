import type {
  AnimeDetailData,
  AnimeListParams,
  AnimeListResponse,
  ListStatsResponse,
  AuthProvidersResponse,
  CsrfTokenResponse,
  FeaturesResponse,
  FiltersResponse,
  LoginRequest,
  NaturalLanguageRequest,
  NaturalLanguageResponse,
  Recommendation,
  RegisterRequest,
  SeasonsResponse,
  UserResponse,
  UserUpdateRequest,
  VerificationRequired,
  QuizQuestion,
  QuizResponse,
  SavedCard,
  TasteProfile,
  ListEntryPut,
  ListEntryResponse,
  ListParams,
  ListService,
  ListResponse,
  ListStatusesResponse,
  MALImportResponse,
  NewRecommendationsRequest,
  NewRecommendationsResponse,
  UpcomingEpisode,
} from "./types";

export function normalizeApiBaseUrl(configuredBase: string | undefined) {
  // Use the same origin by default so Vite or Nginx can proxy /api to the backend.
  const value = configuredBase ?? "/api";
  return value.replace(/\/api\/?$/, "").replace(/\/$/, "");
}
const baseUrl = normalizeApiBaseUrl(import.meta.env.VITE_API_URL);
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string
  ) {
    super(message);
    this.name = "ApiError";
  }
}
export function apiDetailMessage(
  detail: unknown,
  fallback = "Request failed"
): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.flatMap((item: unknown) => {
      if (!item || typeof item !== "object" || !("msg" in item)) return [];
      const value = (item as { msg?: unknown }).msg;
      return typeof value === "string" && value.trim() ? [value] : [];
    });
    if (messages.length) return messages.join("; ");
  }
  return fallback;
}
export function getErrorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message.trim()
    ? error.message
    : fallback;
}
// A sleeping free host needs up to a minute to answer its first request.
const REQUEST_TIMEOUT_MS = 75_000;
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, REQUEST_TIMEOUT_MS);
  const forwardAbort = () => controller.abort();
  if (init.signal?.aborted) controller.abort();
  else init.signal?.addEventListener("abort", forwardAbort, { once: true });

  try {
    const response = await fetch(`${baseUrl}${path}`, {
      ...init,
      credentials: "include",
      signal: controller.signal,
      headers: {
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
    if (!response.ok) {
      let message = response.statusText || "Request failed";
      let code: string | undefined;
      try {
        const data: unknown = await response.json();
        if (data && typeof data === "object" && "detail" in data) {
          message = apiDetailMessage(
            (data as { detail?: unknown }).detail,
            message
          );
        }
        if (
          data &&
          typeof data === "object" &&
          "code" in data &&
          typeof (data as { code?: unknown }).code === "string"
        )
          code = (data as { code: string }).code;
      } catch {
        /* response has no JSON body */
      }
      throw new ApiError(
        typeof message === "string" ? message : "Request failed",
        response.status,
        code
      );
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  } catch (error) {
    if (timedOut) {
      throw new ApiError(
        "The server took too long to respond. Try again in a minute.",
        0
      );
    }
    throw error;
  } finally {
    window.clearTimeout(timeoutId);
    init.signal?.removeEventListener("abort", forwardAbort);
  }
}
export function buildAnimeQuery(params: AnimeListParams): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => query.append(key, item));
    else query.set(key, String(value));
  }
  return query.toString();
}
export const api = {
  features: (signal?: AbortSignal) =>
    request<FeaturesResponse>("/api/features", { signal }),
  askRecommendations: async (
    body: NaturalLanguageRequest,
    signal?: AbortSignal
  ) => {
    const csrf = await api.csrf(signal);
    return request<NaturalLanguageResponse>("/api/recs/ask", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf.csrf_token },
      body: JSON.stringify(body),
      signal,
    });
  },
  anime: (params: AnimeListParams, signal?: AbortSignal) =>
    request<AnimeListResponse>(`/api/anime?${buildAnimeQuery(params)}`, {
      signal,
    }),
  filters: (includeMature: boolean) =>
    request<FiltersResponse>(
      `/api/anime/filters?includeMature=${includeMature}`
    ),
  detail: (id: number, includeMature: boolean) =>
    request<AnimeDetailData>(`/api/anime/${id}?includeMature=${includeMature}`),
  seasons: (id: number, includeMature: boolean) =>
    request<SeasonsResponse>(
      `/api/anime/${id}/seasons?includeMature=${includeMature}`
    ),
  similar: (id: number, includeMature: boolean) =>
    request<Recommendation[]>(
      `/api/recs/similar/${id}?includeMature=${includeMature}`
    ),
  quiz: (signal?: AbortSignal) =>
    request<QuizQuestion[]>("/api/quiz", { signal }),
  newRecommendations: async (body: NewRecommendationsRequest) => {
    const csrf = await api.csrf();
    return request<NewRecommendationsResponse>("/api/recs/new", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf.csrf_token },
      body: JSON.stringify(body),
    });
  },
  quizRecommendations: async (
    answers: Record<string, string>,
    includeMature: boolean
  ) => {
    const csrf = await api.csrf();
    return request<QuizResponse>("/api/recs/quiz", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf.csrf_token },
      body: JSON.stringify({ answers, includeMature }),
    });
  },
  startRecommendations: (
    likedIds: number[],
    includeMature: boolean,
    matchAll?: boolean
  ) =>
    request<Recommendation[]>("/api/recs/start", {
      method: "POST",
      body: JSON.stringify({
        liked_ids: likedIds,
        match_all: matchAll,
        include_mature: includeMature,
      }),
    }),
  myRecommendations: (includeMature: boolean) =>
    request<Recommendation[]>(`/api/recs/me?includeMature=${includeMature}`),
  planningPick: (seen: number[], includeMature: boolean) => {
    const query = new URLSearchParams({ includeMature: String(includeMature) });
    seen.forEach((id) => query.append("seen", String(id)));
    return request<Recommendation | null>(`/api/recs/pick?${query.toString()}`);
  },
  hideRecommendation: async (animeId: number) => {
    const csrf = await api.csrf();
    return request<{ anime_ids: number[] }>(`/api/recs/feedback/${animeId}`, {
      method: "PUT",
      headers: { "X-CSRF-Token": csrf.csrf_token },
    });
  },
  list: (params: ListParams) => {
    const query = new URLSearchParams({
      sort: params.sort,
      page: String(params.page),
      pageSize: String(params.pageSize),
      includeMature: String(params.includeMature),
    });
    if (params.status) query.set("status", params.status);
    if (params.q) query.set("q", params.q);
    return request<ListResponse>(`/api/list?${query.toString()}`);
  },
  listStats: (includeMature: boolean) =>
    request<ListStatsResponse>(
      `/api/list/stats?includeMature=${includeMature}`
    ),
  upcomingEpisodes: (includeMature: boolean) =>
    request<UpcomingEpisode[]>(
      `/api/list/upcoming?includeMature=${includeMature}`
    ),
  listStatuses: (ids: number[], includeMature: boolean) =>
    request<ListStatusesResponse>(
      `/api/list/statuses?ids=${ids.join(",")}&includeMature=${includeMature}`
    ),
  updateListEntry: async (animeId: number, body: ListEntryPut) => {
    const csrf = await api.csrf();
    return request<ListEntryResponse>(`/api/list/${animeId}`, {
      method: "PUT",
      headers: { "X-CSRF-Token": csrf.csrf_token },
      body: JSON.stringify(body),
    });
  },
  importMALList: async (file: File, dryRun: boolean) => {
    const csrf = await api.csrf();
    return request<MALImportResponse>(`/api/list/import?dry_run=${dryRun}`, {
      method: "POST",
      headers: {
        "X-CSRF-Token": csrf.csrf_token,
        "Content-Type": "application/octet-stream",
      },
      body: file,
    });
  },
  importMALUsername: async (
    username: string,
    service: ListService,
    dryRun: boolean
  ) => {
    const csrf = await api.csrf();
    return request<MALImportResponse>(
      `/api/list/import/username?dry_run=${dryRun}`,
      {
        method: "POST",
        headers: { "X-CSRF-Token": csrf.csrf_token },
        body: JSON.stringify({ username, service }),
      }
    );
  },
  deleteListEntry: async (animeId: number) => {
    const csrf = await api.csrf();
    return request<{ message: string }>(`/api/list/${animeId}`, {
      method: "DELETE",
      headers: { "X-CSRF-Token": csrf.csrf_token },
    });
  },
  createCard: (body: { username: string; service: ListService }) =>
    request<SavedCard>("/api/cards", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createCompat: (body: {
    a: string;
    b: string;
    a_service: ListService;
    b_service: ListService;
  }) =>
    request<SavedCard>("/api/compat", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  savedCard: (slug: string) =>
    request<SavedCard>(`/api/cards/${encodeURIComponent(slug)}`),
  deleteCard: (slug: string) =>
    request<void>(`/api/cards/${encodeURIComponent(slug)}`, {
      method: "DELETE",
    }),
  cardImageUrl: (slug: string) =>
    `${baseUrl}/api/cards/${encodeURIComponent(slug)}/image`,
  // The API page carries the preview tags, then forwards to the card.
  cardShareUrl: (slug: string) =>
    new URL(
      `${baseUrl}/api/cards/${encodeURIComponent(slug)}/share`,
      window.location.origin
    ).href,
  me: () => request<UserResponse | null>("/api/auth/me"),
  providers: () => request<AuthProvidersResponse>("/api/auth/providers"),
  login: (body: LoginRequest) =>
    request<UserResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  register: (body: RegisterRequest) =>
    request<UserResponse | VerificationRequired>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  forgotPassword: (email: string) =>
    request<{ message: string }>("/api/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  resetPassword: (token: string, password: string) =>
    request<{ message: string }>("/api/auth/reset-password", {
      method: "POST",
      body: JSON.stringify({ token, password }),
    }),
  requestVerification: (email: string) =>
    request<{ message: string }>("/api/auth/request-verification", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  verifyEmail: (token: string) =>
    request<{ message: string }>("/api/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  resendVerification: async () => {
    const csrf = await api.csrf();
    return request<{ message: string }>("/api/auth/resend-verification", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf.csrf_token },
    });
  },
  logout: async () => {
    const csrf = await api.csrf();
    return request<Record<string, string>>("/api/auth/logout", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf.csrf_token },
    });
  },
  tasteProfile: () => request<TasteProfile>("/api/auth/me/taste-profile"),
  saveTasteProfile: async (body: TasteProfile) => {
    const csrf = await api.csrf();
    return request<TasteProfile>("/api/auth/me/taste-profile", {
      method: "PUT",
      headers: { "X-CSRF-Token": csrf.csrf_token },
      body: JSON.stringify(body),
    });
  },
  deleteMe: async () => {
    const csrf = await api.csrf();
    return request<Record<string, string>>("/api/auth/me", {
      method: "DELETE",
      headers: { "X-CSRF-Token": csrf.csrf_token },
    });
  },
  googleLogin: () => `${baseUrl}/api/auth/google/login`,
  // Plain links: the browser downloads using the session cookie.
  listExportUrl: (format: "json" | "xml", includeMature: boolean) =>
    `${baseUrl}/api/list/export?format=${format}&includeMature=${includeMature}`,
  accountExportUrl: () => `${baseUrl}/api/auth/me/export`,
  csrf: (signal?: AbortSignal) =>
    request<CsrfTokenResponse>("/api/auth/csrf", { signal }),
  updateMe: async (body: UserUpdateRequest) => {
    const csrf = await api.csrf();
    return request<UserResponse>("/api/auth/me", {
      method: "PATCH",
      headers: { "X-CSRF-Token": csrf.csrf_token },
      body: JSON.stringify(body),
    });
  },
};
