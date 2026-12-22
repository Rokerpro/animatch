import { useCallback } from "react";
import { api, getErrorMessage } from "../api/client";
import { useToast } from "../components/useToast";
import { markQuizProfileSaved, readSavedQuiz } from "../quizStorage";
import { markStartProfileSaved, readSavedStart } from "../startStorage";

/** After sign-in, moves quiz answers kept in this browser into the account. */
export function useSaveLocalProfile() {
  const { showToast } = useToast();
  return useCallback(
    async (userId: number, isNewAccount: boolean) => {
      const quiz = readSavedQuiz();
      const start = readSavedStart();
      const needsSave = Boolean(
        (quiz && quiz.profileSavedFor !== userId) ||
        (start && start.profile_saved_for !== userId)
      );
      if (!quiz && !start) return;
      if (isNewAccount && !needsSave) return;
      const markSaved = () => {
        if (quiz) markQuizProfileSaved(userId);
        if (start) markStartProfileSaved(userId);
      };
      try {
        if (!isNewAccount) {
          const profile = await api.tasteProfile();
          const hasProfile =
            Boolean(
              profile.quiz_answers && Object.keys(profile.quiz_answers).length
            ) || profile.liked_ids.length > 0;
          if (hasProfile) {
            markSaved();
            showToast("Your saved profile was kept", "info");
            return;
          }
          if (!needsSave) return;
        }
        await api.saveTasteProfile({
          quiz_answers: quiz?.answers ?? null,
          liked_ids: start?.liked_ids ?? [],
        });
        markSaved();
        showToast("Saved your answers", "success");
      } catch (reason) {
        showToast(
          getErrorMessage(reason, "Could not save your profile"),
          "error"
        );
      }
    },
    [showToast]
  );
}
