import type { ReactNode } from "react";
import { Link, Routes, Route } from "react-router-dom";
import { Navbar } from "./components/Navbar";
import { SlowServerNotice } from "./components/SlowServerNotice";
import { ToastProvider } from "./components/ToastProvider";
import { AuthProvider } from "./auth/AuthContext";
import { BrowsePage } from "./pages/BrowsePage";
import { AnimeDetailPage } from "./pages/AnimeDetailPage";
import { SimilarAnimePage } from "./pages/SimilarAnimePage";
import { LoginPage, RegisterPage, SettingsPage } from "./pages/AuthPages";
import {
  ForgotPasswordPage,
  ResetPasswordPage,
  VerifyEmailPage,
} from "./pages/AccountEmailPages";
import { CompatPage, TasteCardPage } from "./pages/CardPages";
import { LandingPage, QuizPage, ResultsPage } from "./pages/QuizPages";
import { ForYouPage } from "./pages/ForYouPage";
import { ListPage } from "./pages/ListPage";
import { MALImportPage } from "./pages/MALImportPage";
import { NewPage } from "./pages/NewPage";
import { AskPage } from "./pages/AskPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PrivacyPage } from "./pages/PrivacyPage";

function AniListFooter() {
  return (
    <footer className="app-footer">
      <div className="app-footer-inner">
        <p>
          Anime data and cover art from{" "}
          <a href="https://anilist.co" rel="noreferrer">
            AniList
          </a>
          .
        </p>
        <Link className="app-footer-link" to="/privacy">
          Privacy
        </Link>
        <span aria-hidden="true" className="wordmark">
          <span>Ani</span>
          <span className="wordmark-accent">Match</span>
        </span>
      </div>
    </footer>
  );
}

function PageShell({ children }: { children: ReactNode }) {
  return (
    <div className="app-shell">
      <a className="skip-link sr-only focus:not-sr-only" href="#main-content">
        Skip to content
      </a>
      <Navbar />
      <SlowServerNotice />
      <main className="app-main" id="main-content">
        {children}
      </main>
      <AniListFooter />
    </div>
  );
}

export function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <PageShell>
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/quiz" element={<QuizPage />} />
            <Route path="/results" element={<ResultsPage />} />
            <Route path="/browse" element={<BrowsePage />} />
            <Route path="/anime/:id" element={<AnimeDetailPage />} />
            <Route path="/similar/:id" element={<SimilarAnimePage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route path="/verify-email" element={<VerifyEmailPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/for-you" element={<ForYouPage />} />
            <Route path="/list" element={<ListPage />} />
            <Route path="/import" element={<MALImportPage />} />
            <Route path="/card/:slug?" element={<TasteCardPage />} />
            <Route path="/match/:slug?" element={<CompatPage />} />
            <Route path="/new" element={<NewPage />} />
            <Route path="/ask" element={<AskPage />} />
            <Route path="/privacy" element={<PrivacyPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </PageShell>
      </AuthProvider>
    </ToastProvider>
  );
}

export default App;
