import type { ReactNode } from "react";
import { CircleAlert } from "lucide-react";
import { PageTitle } from "./PageTitle";
import { PosterStack } from "./PosterStack";
import "../styles/account.css";

export function AuthLayout({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
}) {
  return (
    <section className="auth-page">
      <div className="auth-main">
        <PageTitle lead={title} />
        <p className="page-subtitle">{subtitle}</p>
        {children}
      </div>
      <aside className="auth-aside">
        <PosterStack />
        <div className="auth-aside-copy">
          <h2>Your list follows you.</h2>
          <p>
            Saved titles, For You picks and quiz results stay with your account,
            on any device.
          </p>
        </div>
      </aside>
    </section>
  );
}

export function AuthError({ message }: { message: string }) {
  if (!message) return null;
  return (
    <div className="status-box status-error auth-error" role="alert">
      <CircleAlert aria-hidden="true" />
      <p>{message}</p>
    </div>
  );
}
