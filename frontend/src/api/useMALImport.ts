import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type { ListService, MALImportResponse } from "./types";

export type MALImportSource =
  | { kind: "file"; file: File }
  | { kind: "username"; username: string; service: ListService };

export function useMALImport() {
  const queryClient = useQueryClient();
  return useMutation<
    MALImportResponse,
    Error,
    { source: MALImportSource; dryRun: boolean }
  >({
    mutationFn: ({ source, dryRun }) =>
      source.kind === "file"
        ? api.importMALList(source.file, dryRun)
        : api.importMALUsername(source.username, source.service, dryRun),
    onSuccess: (_result, variables) =>
      variables.dryRun
        ? undefined
        : Promise.all([
            queryClient.invalidateQueries({ queryKey: ["list-statuses"] }),
            queryClient.invalidateQueries({ queryKey: ["list"] }),
            queryClient.invalidateQueries({ queryKey: ["list-stats"] }),
            queryClient.invalidateQueries({ queryKey: ["list-upcoming"] }),
            queryClient.invalidateQueries({
              queryKey: ["my-recommendations"],
            }),
          ]),
  });
}
