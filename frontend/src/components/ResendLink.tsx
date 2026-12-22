import { useState } from "react";
import { api, getErrorMessage } from "../api/client";

/** Sends a new confirmation link to someone who can't sign in yet. */
export function ResendLink({ email }: { email: string }) {
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState("");
  async function send() {
    setSending(true);
    try {
      setMessage((await api.requestVerification(email)).message);
    } catch (reason) {
      setMessage(getErrorMessage(reason, "Could not send the link"));
    } finally {
      setSending(false);
    }
  }
  return (
    <div className="auth-resend">
      <button
        className="secondary-action"
        disabled={sending}
        onClick={() => void send()}
        type="button"
      >
        {sending ? "Sending…" : "Send a new link"}
      </button>
      <p role="status">{message}</p>
    </div>
  );
}
