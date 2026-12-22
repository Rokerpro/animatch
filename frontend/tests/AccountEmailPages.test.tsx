import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../src/api/client";
import { useAuth } from "../src/auth/useAuth";
import { ToastProvider } from "../src/components/ToastProvider";
import { LoginPage, RegisterPage } from "../src/pages/AuthPages";
import {
  ForgotPasswordPage,
  ResetPasswordPage,
  VerifyEmailPage,
} from "../src/pages/AccountEmailPages";

vi.mock("../src/auth/useAuth", () => ({ useAuth: vi.fn() }));
vi.mock("../src/components/PosterStack", () => ({ PosterStack: () => null }));

const refresh = vi.fn().mockResolvedValue(undefined);
let client: QueryClient;

function renderAt(path: string, element: React.ReactNode) {
  client = new QueryClient();
  client.setQueryData(["me"], { id: 7 });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    user: null,
    refresh,
  } as unknown as ReturnType<typeof useAuth>);
});

describe("account email pages", () => {
  it("asks for a reset link without saying whether the account exists", async () => {
    const send = vi
      .spyOn(api, "forgotPassword")
      .mockResolvedValue({ message: "ok" });
    renderAt("/forgot-password", <ForgotPasswordPage />);
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "a@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "If an account exists for a@example.com"
    );
    expect(send).toHaveBeenCalledWith("a@example.com");
  });

  it("changes the password and clears the signed-in user", async () => {
    const reset = vi
      .spyOn(api, "resetPassword")
      .mockResolvedValue({ message: "ok" });
    renderAt("/reset-password?token=abc", <ResetPasswordPage />);
    const fill = (label: string, value: string) =>
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fill("New password", "long-enough-1");
    fill("Repeat new password", "different-one");
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("don’t match");
    expect(reset).not.toHaveBeenCalled();

    fill("Repeat new password", "long-enough-1");
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Password changed")).toBeInTheDocument();
    expect(reset).toHaveBeenCalledWith("abc", "long-enough-1");
    expect(client.getQueryData(["me"])).toBeNull();
  });

  it("offers a new link when the token is missing", () => {
    renderAt("/reset-password", <ResetPasswordPage />);
    expect(
      screen.getByRole("link", { name: "Get a new link" })
    ).toHaveAttribute("href", "/forgot-password");
  });

  it("confirms an email only after a click", async () => {
    const verify = vi
      .spyOn(api, "verifyEmail")
      .mockResolvedValue({ message: "ok", user: null });
    renderAt("/verify-email?token=abc", <VerifyEmailPage />);
    expect(verify).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm email" }));
    expect(await screen.findByText("Email confirmed")).toBeInTheDocument();
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("shows why an expired link failed", async () => {
    vi.spyOn(api, "verifyEmail").mockRejectedValue(
      new ApiError("This verification link is invalid or has expired.", 400)
    );
    renderAt("/verify-email?token=old", <VerifyEmailPage />);
    fireEvent.click(screen.getByRole("button", { name: "Confirm email" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("expired");
  });

  it("signs in after confirming when the server returns a user", async () => {
    vi.spyOn(api, "verifyEmail").mockResolvedValue({
      message: "ok",
      user: {
        id: 9,
        email: "a@example.com",
        display_name: "A",
        show_mature: false,
        created_at: "2026-01-01",
      },
    });
    renderAt("/verify-email?token=abc", <VerifyEmailPage />);
    fireEvent.click(screen.getByRole("button", { name: "Confirm email" }));
    await screen.findByText("Email confirmed");
    expect(client.getQueryData(["me"])).toMatchObject({ id: 9 });
  });

  it("asks a new user to check their email instead of signing in", async () => {
    vi.spyOn(api, "providers").mockResolvedValue({ google: false });
    vi.spyOn(api, "register").mockResolvedValue({
      verification_required: true,
      email: "a@example.com",
    });
    const resend = vi
      .spyOn(api, "requestVerification")
      .mockResolvedValue({ message: "A new link was sent." });
    renderAt("/register", <RegisterPage />);
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "a@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "long-enough-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Check your email")).toBeInTheDocument();
    expect(client.getQueryData(["me"])).toEqual({ id: 7 });
    fireEvent.click(screen.getByRole("button", { name: "Send a new link" }));
    expect(await screen.findByText("A new link was sent.")).toBeInTheDocument();
    expect(resend).toHaveBeenCalledWith("a@example.com");
  });

  it("offers a new link when sign-in needs a confirmed email", async () => {
    vi.spyOn(api, "providers").mockResolvedValue({ google: false });
    vi.spyOn(api, "login").mockRejectedValue(
      new ApiError("Confirm your email first.", 403, "email_unverified")
    );
    renderAt("/login", <LoginPage />);
    expect(
      screen.queryByRole("button", { name: "Send a new link" })
    ).toBeNull();
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "a@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "long-enough-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(
      await screen.findByRole("button", { name: "Send a new link" })
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Confirm your email");
  });
});
