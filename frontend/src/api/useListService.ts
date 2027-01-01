import { useState } from "react";
import type { ListService } from "./types";
import { useFeatures } from "./useFeatures";

export const serviceNames: Record<ListService, string> = {
  mal: "MyAnimeList",
  anilist: "AniList",
};

/** Which site a username belongs to. AniList always works, MyAnimeList may be off. */
export function useListService(initial: ListService = "mal") {
  const { data } = useFeatures();
  const [picked, setService] = useState(initial);
  const malEnabled = !data || data.mal_username_import === true;
  const service: ListService = malEnabled ? picked : "anilist";
  return { service, setService, malEnabled };
}
