import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace }), useSearchParams: () => new URLSearchParams(), usePathname: () => "/" }));
vi.mock("next/link", () => ({ default: ({ href, children, ...p }: { href: string; children: React.ReactNode }) => <a href={href} {...p}>{children}</a> }));

import { AuthForm, validateAuth } from "@/components/auth-form";
import { ConnectRepoForm } from "@/components/connect-repo-form";
import { DiffView } from "@/components/issues/diff-view";
import { RepoStatusBadge } from "@/components/status";
import { ApiError } from "@/lib/api";

beforeEach(() => { push.mockReset(); replace.mockReset(); vi.unstubAllGlobals(); });

describe("validateAuth", () => {
  it("validates signup fields", () => {
    expect(validateAuth("signup", { email: "nope", password: "short", displayName: " " })).toEqual({ email: "Enter a valid email address.", displayName: "Enter your name.", password: "Use at least 10 characters." });
    expect(validateAuth("signup", { email: "a@b.co", password: "long-enough-pw", displayName: "A" })).toEqual({});
  });
  it("only requires a password on login", () => {
    expect(validateAuth("login", { email: "a@b.co", password: "x", displayName: "" })).toEqual({});
    expect(validateAuth("login", { email: "a@b.co", password: "", displayName: "" }).password).toBeTruthy();
  });
});

describe("<AuthForm>", () => {
  it("shows field errors and does not call the API when invalid", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthForm mode="signup" />);
    await userEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Use at least 10 characters.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the server error and keeps the user on the page", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401, statusText: "", json: async () => ({ error: { code: "invalid_credentials", message: "Incorrect email or password." } }) }));
    render(<AuthForm mode="login" />);
    await userEvent.type(screen.getByLabelText(/email/i), "a@b.co");
    await userEvent.type(screen.getByLabelText(/password/i), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: /sign in|log in/i }));
    expect(await screen.findByText("Incorrect email or password.")).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("<ConnectRepoForm>", () => {
  it("rejects non-GitHub input without calling the API", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<ConnectRepoForm />);
    await userEvent.type(screen.getByLabelText("GitHub repository URL"), "https://gitlab.com/a/b");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText(/Enter a public GitHub repository URL/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("navigates to the repository after a successful connect", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 202, json: async () => ({ repository: { id: "11111111-1111-1111-1111-111111111111" }, job: {}, already_connected: false }) }));
    render(<ConnectRepoForm />);
    await userEvent.type(screen.getByLabelText("GitHub repository URL"), "https://github.com/expressjs/express");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/repositories/11111111-1111-1111-1111-111111111111"));
  });

  it("shows API errors (e.g. repository not found)", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 404, statusText: "", json: async () => ({ error: { code: "not_found", message: "Repository not found on GitHub." } }) }));
    render(<ConnectRepoForm />);
    await userEvent.type(screen.getByLabelText("GitHub repository URL"), "acme/missing");
    fireEvent.submit(screen.getByRole("form", { name: "Connect repository" }));
    expect(await screen.findByText("Repository not found on GitHub.")).toBeInTheDocument();
  });
});

describe("<DiffView>", () => {
  it("classifies diff lines", () => {
    render(<DiffView diff={"--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n-old\n+new\n same\n"} />);
    const kinds = Array.from(screen.getByTestId("diff").children).map((c) => c.getAttribute("data-kind"));
    expect(kinds).toEqual(["meta", "meta", "hunk", "del", "add", "ctx"]);
  });
});

describe("<RepoStatusBadge>", () => {
  it.each([["ready", false, "Ready"], ["ready", true, "Partial"], ["failed", false, "Failed"], ["pending", false, "Queued"], ["indexing", false, "Indexing"]] as const)("%s/%s → %s", (status, truncated, label) => {
    render(<RepoStatusBadge status={status} truncated={truncated} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

it("ApiError exposes status and code", () => {
  const e = new ApiError(404, "not_found", "nope");
  expect(e).toBeInstanceOf(Error);
  expect([e.status, e.code, e.message]).toEqual([404, "not_found", "nope"]);
});
