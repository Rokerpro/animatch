// Response and request shapes mirror docs/openapi.json.
export interface AnimeCardData {
  id: number;
  title: string;
  titleRomaji?: string | null;
  titleEnglish?: string | null;
  titleNative?: string | null;
  coverImage?: string | null;
  coverColor?: string | null;
  bannerImage?: string | null;
  format?: string | null;
  status?: string | null;
  episodes?: number | null;
  duration?: number | null;
  year?: number | null;
  score?: number | null;
  popularity?: number;
  isAdult?: boolean;
  genres?: string[];
}
export interface AnimeDetailData extends AnimeCardData {
  synopsis?: string | null;
  season?: string | null;
  seasonYear?: number | null;
  studio?: string | null;
  source?: string | null;
  idMal?: number | null;
  synonyms?: string[];
  tags?: string[];
  tagDetails?: TagDetail[];
  streamingLinks?: { site: string; url: string }[];
  trailerUrl?: string | null;
}
export interface TagDetail {
  name: string;
  rank?: number;
  isSpoiler?: boolean;
}
export interface SeasonItem {
  id: number;
  title: string;
  coverImage?: string | null;
  coverColor?: string | null;
  format?: string | null;
  year?: number | null;
  episodes?: number | null;
}
export interface MainStoryItem extends SeasonItem {
  position: number;
  isCurrent: boolean;
}
export interface ExtraItem extends SeasonItem {
  relation: "SIDE_STORY" | "SPIN_OFF" | "SUMMARY" | "ALTERNATIVE";
}
export interface SeasonsResponse {
  main: MainStoryItem[];
  extras: ExtraItem[];
}
export interface PageInfo {
  total: number;
  currentPage: number;
  lastPage: number;
  perPage: number;
  hasNextPage: boolean;
}
export interface AnimeListResponse {
  items: AnimeCardData[];
  pageInfo: PageInfo;
}
export interface Explanation {
  sharedGenres?: string[];
  sharedTags?: string[];
  seedTitles?: string[];
  quizAnswers?: string[];
}
export interface Recommendation extends AnimeCardData {
  reason?: string;
  similarity?: number | null;
  rawCosine?: number | null;
  rankSim?: number | null;
  rankTaste?: number | null;
  qualityScore?: number | null;
  finalScore?: number | null;
  preMmrRank?: number | null;
  explanation?: Explanation;
}
export interface QuizAnswerOption {
  id: string;
  label: string;
}
export interface QuizQuestion {
  id: string;
  label: string;
  type?: string;
  answers: QuizAnswerOption[];
}
export interface QuizResponse {
  results: Recommendation[];
  quizVecStored: boolean;
}
export interface NewRecommendationsRequest {
  quiz_answers: Record<string, string>;
}
export interface NewRecommendationsResponse {
  results: Recommendation[];
  mode: "novelty" | "quiz_fallback";
}
export interface FiltersResponse {
  genres: string[];
  tags: string[];
}
export interface UserResponse {
  id: number;
  email: string;
  display_name: string;
  show_mature: boolean;
  taste_profile?: Record<string, unknown> | null;
  created_at: string;
  email_verified_at?: string | null;
}
export type ListService = "mal" | "anilist";
export interface TasteCardData {
  // Cards saved before AniList support have no service.
  service?: ListService;
  username: string;
  archetype: string;
  tagline: string;
  roast: string;
  topGenres: string[];
  topTags: string[];
  ratedCount: number;
  unusualOpinion: {
    anime: AnimeCardData;
    rating: number;
    average: number;
  } | null;
  picks: AnimeCardData[];
}
export interface CompatData {
  usernameA: string;
  usernameB: string;
  serviceA?: ListService;
  serviceB?: ListService;
  match: number;
  summary: string;
  sharedCount: number;
  sharedFavorites: AnimeCardData[];
  disagreement: {
    anime: AnimeCardData;
    ratingA: number;
    ratingB: number;
  } | null;
  watchTogether: AnimeCardData[];
}
export interface SavedCard {
  slug: string;
  kind: "card" | "compat";
  createdAt: string;
  card: TasteCardData | null;
  compat: CompatData | null;
}
export interface VerificationRequired {
  verification_required: true;
  email: string;
}
export interface AuthProvidersResponse {
  google: boolean;
}
export interface CsrfTokenResponse {
  csrf_token: string;
}
export interface LoginRequest {
  email: string;
  password: string;
}
export interface RegisterRequest extends LoginRequest {
  display_name?: string | null;
}
export interface UserUpdateRequest {
  display_name?: string | null;
  show_mature?: boolean | null;
}
export interface TasteProfile {
  quiz_answers: Record<string, string> | null;
  liked_ids: number[];
}
export interface AnimeListParams {
  q?: string;
  genres?: string[];
  excludeGenres?: string[];
  tags?: string[];
  format?: string;
  yearMin?: number;
  yearMax?: number;
  minScore?: number;
  maxEpisodes?: number;
  status?: string;
  sort?: string;
  page?: number;
  pageSize?: number;
  includeMature: boolean;
}
export type ListStatus =
  "planning" | "watching" | "completed" | "dropped" | "on_hold";
export type ListSort = "updated" | "rating" | "title";
export interface ListEntryPut {
  status?: ListStatus;
  rating?: number | null;
  progress?: number;
}
export interface ListEntryResponse {
  id: number;
  animeId: number;
  anime: AnimeCardData;
  status: ListStatus;
  rating: number | null;
  progress: number;
  source: "manual" | "mal_import" | "anilist_import";
  addedAt: string;
  updatedAt: string;
}
export interface ListResponse {
  items: ListEntryResponse[];
  pageInfo: PageInfo;
}
export interface ListStatsResponse {
  total: number;
  byStatus: Record<ListStatus, number>;
  ratedCount: number;
  meanRating: number | null;
}

export interface ListAnimeStatus {
  animeId: number;
  status: ListStatus;
  rating: number | null;
}
export interface ListStatusesResponse {
  items: ListAnimeStatus[];
}
export interface UpcomingEpisode {
  animeId: number;
  episode: number;
  airingAt: string;
}
export interface ListParams {
  q?: string;
  status?: ListStatus;
  sort: ListSort;
  page: number;
  pageSize: number;
  includeMature: boolean;
}
export interface MALUnmatchedEntry {
  title: string;
}
export interface MALImportResponse {
  total_entries: number;
  to_import: number;
  skipped_existing: number;
  unmatched_count: number;
  unmatched: MALUnmatchedEntry[];
}
export interface FeaturesResponse {
  natural_language: boolean;
  mal_username_import?: boolean;
}
export interface NaturalLanguageRequest {
  text: string;
}
export interface UnderstoodQuizAnswer {
  question_id: string;
  question_label: string;
  answer_id: string;
  answer_label: string;
}
export interface UnderstoodSeedTitle {
  id: number;
  title: string;
}
export interface NaturalLanguageUnderstood {
  quiz_answers: UnderstoodQuizAnswer[];
  matched_seed_titles: UnderstoodSeedTitle[];
  unmatched_seed_titles: string[];
}
export interface NaturalLanguageResponse {
  results: Recommendation[];
  understood: NaturalLanguageUnderstood;
  message?: string | null;
}
export interface ValidationErrorItem {
  loc: Array<string | number>;
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown> | null;
}
export interface ApiErrorResponse {
  detail: string | ValidationErrorItem[];
  code?: string | null;
}
