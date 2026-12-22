import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, getErrorMessage } from "../api/client";
import { queryKeys } from "../api/hooks";
import { useAuth } from "../auth/useAuth";
import { useSaveLocalProfile } from "../auth/useSaveLocalProfile";
import { AuthError, AuthLayout } from "../components/AuthLayout";

/** Runs one request at a time and keeps its error and done state. */
function useSubmit(fallback: string) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  async function run(action: () => Promise<unknown>) {
    if (submitting) return;
    setSubmitting(true);
    setError("");
    try {
      await action();
      setDone(true);
    } catch (reason) {
      setError(getErrorMessage(reason, fallback));
    } finally {
      setSubmitting(false);
    }
  }
  return { submitting, error, done, setError, run };
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const { submitting, error, done, run } = useSubmit(
    "Could not send the reset link"
  );
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(() => api.forgotPassword(email));
  }
  return (
    <AuthLayout
      title="Reset your password"
      subtitle="We’ll email you a link to choose a new one."
    >
      {done ? (
        <p className="auth-notice" role="status">
          If an account exists for {email}, a reset link is on its way. Check
          your spam folder if it doesn’t arrive in a few minutes.
        </p>
      ) : (
        <form className="auth-form" onSubmit={submit}>
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              required
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <AuthError message={error} />
          <button disabled={submitting} type="submit">
            {submitting ? "Sending…" : "Send reset link"}
          </button>
        </form>
      )}
      <p className="auth-switch">
        <Link to="/login">Back to sign in</Link>
      </p>
    </AuthLayout>
  );
}

export function ResetPasswordPage() {
  const token = useSearchParams()[0].get("token") ?? "";
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const queryClient = useQueryClient();
  const { submitting, error, done, setError, run } = useSubmit(
    "Could not change your password"
  );
  function submit(event: FormEvent) {
    event.preventDefault();
    if (password !== repeat) {
      setError("The passwords don’t match.");
      return;
    }
    void run(async () => {
      await api.resetPassword(token, password);
      // The reset signs out every session, including one in this browser.
      queryClient.setQueryData(queryKeys.me, null);
    });
  }
  if (done)
    return (
      <AuthLayout
        title="Password changed"
        subtitle="You’ve been signed out everywhere. Sign in with your new password."
      >
        <p className="auth-notice">
          <Link className="primary-action" to="/login">
            Sign in
          </Link>
        </p>
      </AuthLayout>
    );
  if (!token)
    return (
      <AuthLayout
        title="Link not complete"
        subtitle="Open the full link from your email, or ask for a new one."
      >
        <p className="auth-notice">
          <Link className="primary-action" to="/forgot-password">
            Get a new link
          </Link>
        </p>
      </AuthLayout>
    );
  return (
    <AuthLayout
      title="Choose a new password"
      subtitle="This signs you out on every device."
    >
      <form className="auth-form" onSubmit={submit}>
        <div className="field">
          <label className="field" htmlFor="new-password">
            <span>New password</span>
            <input
              id="new-password"
              type="password"
              required
              minLength={10}
              maxLength={128}
              autoComplete="new-password"
              aria-describedby="new-password-hint"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <p className="field-hint" id="new-password-hint">
            At least 10 characters.
          </p>
        </div>
        <label className="field">
          <span>Repeat new password</span>
          <input
            type="password"
            required
            autoComplete="new-password"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value)}
          />
        </label>
        <AuthError message={error} />
        <button disabled={submitting} type="submit">
          {submitting ? "Saving…" : "Change password"}
        </button>
      </form>
      <p className="auth-switch">
        Link expired? <Link to="/forgot-password">Get a new one</Link>
      </p>
    </AuthLayout>
  );
}

export function VerifyEmailPage() {
  const token = useSearchParams()[0].get("token") ?? "";
  const { user, refresh } = useAuth();
  const queryClient = useQueryClient();
  const saveLocalProfile = useSaveLocalProfile();
  const { submitting, error, done, run } = useSubmit(
    "Could not confirm your email"
  );
  if (done)
    return (
      <AuthLayout
        title="Email confirmed"
        subtitle="Thanks, your address is confirmed."
      >
        <p className="auth-notice">
          <Link className="primary-action" to={user ? "/browse" : "/login"}>
            {user ? "Browse anime" : "Sign in"}
          </Link>
        </p>
      </AuthLayout>
    );
  // Confirming takes a click, so mail scanners that open links can't use the token.
  return (
    <AuthLayout
      title="Confirm your email"
      subtitle={
        token
          ? "If you didn’t create an AniMatch account with this address, close this page."
          : "Open the full link from your email, or ask for a new one."
      }
    >
      <div className="auth-form">
        <AuthError message={error} />
        {token && (
          <button
            disabled={submitting}
            onClick={() =>
              void run(async () => {
                const verified = await api.verifyEmail(token);
                if (verified.user) {
                  queryClient.setQueryData(queryKeys.me, verified.user);
                  void saveLocalProfile(verified.user.id, false);
                }
                await refresh();
              })
            }
            type="submit"
          >
            {submitting ? "Confirming…" : "Confirm email"}
          </button>
        )}
      </div>
      {(error || !token) && (
        <p className="auth-switch">
          {user ? (
            <Link to="/settings">Send a new link from Settings</Link>
          ) : (
            <Link to="/login">Sign in to get a new link</Link>
          )}
        </p>
      )}
    </AuthLayout>
  );
}
