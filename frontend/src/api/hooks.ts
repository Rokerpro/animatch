import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import type {
  AnimeListParams,
  ListParams,
  ListStatusesResponse,
} from "./types";
export const queryKeys = {
  anime: (params: AnimeListParams) => ["anime", params] as const,
  filters: (mature: boolean) => ["filters", mature] as const,
  detail: (id: number, mature: boolean) => ["detail", id, mature] as const,
  similar: (id: number, mature: boolean) => ["similar", id, mature] as const,
  blend: (ids: number[], mature: boolean) => ["blend", ids, mature] as const,
  seasons: (id: number, mature: boolean) => ["seasons", id, mature] as const,
  me: ["me"] as const,
  providers: ["providers"] as const,
  list: (params: ListParams) => ["list", params] as const,
  listStatuses: (mature: boolean, ids: number[]) =>
    ["list-statuses", mature, [...ids].sort((a, b) => a - b)] as const,
};
export const useAnime = (params: AnimeListParams) =>
  useQuery({
    queryKey: queryKeys.anime(params),
    queryFn: () => api.anime(params),
    retry: false,
  });
export const useFilters = (mature: boolean) =>
  useQuery({
    queryKey: queryKeys.filters(mature),
    queryFn: () => api.filters(mature),
    retry: false,
  });
export const useAnimeDetail = (id: number, mature: boolean, enabled = true) =>
  useQuery({
    queryKey: queryKeys.detail(id, mature),
    queryFn: () => api.detail(id, mature),
    enabled,
  });
export const useSimilar = (id: number, mature: boolean, enabled = true) =>
  useQuery({
    queryKey: queryKeys.similar(id, mature),
    queryFn: () => api.similar(id, mature),
    enabled,
  });
/** Recommendations that fit every one of the given titles. */
export const useBlend = (ids: number[], mature: boolean, enabled: boolean) =>
  useQuery({
    queryKey: queryKeys.blend(ids, mature),
    queryFn: () => api.startRecommendations(ids, mature, true),
    enabled,
  });
export const useSeasons = (id: number, mature: boolean) =>
  useQuery({
    queryKey: queryKeys.seasons(id, mature),
    queryFn: () => api.seasons(id, mature),
    retry: false,
  });
export const useMe = () =>
  useQuery({ queryKey: queryKeys.me, queryFn: () => api.me(), retry: false });
export const useProviders = () =>
  useQuery({ queryKey: queryKeys.providers, queryFn: () => api.providers() });
export const useList = (params: ListParams, enabled = true) =>
  useQuery({
    queryKey: queryKeys.list(params),
    queryFn: () => api.list(params),
    retry: false,
    enabled,
    placeholderData: (previous) => previous,
  });
/** A new `seen` list asks for a new title; the current one never changes itself. */
export const usePlanningPick = (seen: number[], mature: boolean) =>
  useQuery({
    queryKey: ["planning-pick", mature, seen] as const,
    queryFn: () => api.planningPick(seen, mature),
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
    placeholderData: (previous) => previous,
  });
export const useListStats = (mature: boolean, enabled = true) =>
  useQuery({
    queryKey: ["list-stats", mature] as const,
    queryFn: () => api.listStats(mature),
    enabled,
    retry: false,
  });
export const useUpcomingEpisodes = (mature: boolean, enabled = true) =>
  useQuery({
    queryKey: ["list-upcoming", mature] as const,
    queryFn: () => api.upcomingEpisodes(mature),
    enabled,
    retry: false,
  });
export const useQuizQuestions = (enabled = true) =>
  useQuery({
    queryKey: ["quiz-questions"] as const,
    queryFn: ({ signal }) => api.quiz(signal),
    enabled,
    staleTime: Infinity,
    retry: false,
  });
export const useListStatuses = (
  ids: number[],
  mature: boolean,
  enabled = true
) =>
  useQuery<ListStatusesResponse>({
    queryKey: queryKeys.listStatuses(mature, ids),
    queryFn: () => api.listStatuses(ids, mature),
    enabled: enabled && ids.length > 0 && ids.length <= 50,
    retry: false,
  });
