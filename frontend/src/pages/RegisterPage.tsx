import { useState } from "react";
import type { FormEvent } from "react";

import { useAuth } from "../hooks/useAuth";
import { ApiError } from "../services/api";

interface RegisterPageProps {
  onSuccess: () => void;
  onNavigateLogin: () => void;
}

const MIN_PASSWORD_LENGTH = 12;
const MAX_PASSWORD_LENGTH = 128;

export function RegisterPage({ onSuccess, onNavigateLogin }: RegisterPageProps) {
  const { register } = useAuth();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (password.length < MIN_PASSWORD_LENGTH || password.length > MAX_PASSWORD_LENGTH) {
      setError(
        `Password must be between ${MIN_PASSWORD_LENGTH} and ${MAX_PASSWORD_LENGTH} characters.`,
      );
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      await register({
        email: trimmedEmail,
        password,
        full_name: fullName.trim() || null,
      });
      setSuccess(true);
      setPassword("");
      setConfirmPassword("");
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          setError("Unable to create an account with the provided details.");
        } else if (err.status === 403) {
          setError("Account registration is currently disabled.");
        } else {
          setError(err.message);
        }
      } else {
        setError("Unable to register right now. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 py-16 text-slate-100">
      <section className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/70 p-8 shadow-xl">
        <p className="text-xs font-semibold tracking-widest text-sky-400 uppercase">
          TrustLayer AI
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-white">
          Create your account
        </h1>
        <p className="mt-2 text-sm text-slate-400">
          Set up access to evaluate and govern your AI agents.
        </p>

        {success ? (
          <div className="mt-6 space-y-4">
            <div
              role="status"
              className="rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-3.5 py-3 text-sm text-emerald-200"
            >
              Account created. You can now sign in with your credentials.
            </div>
            <button
              type="button"
              onClick={onSuccess}
              className="w-full rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400"
            >
              Continue to sign in
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
            {error && (
              <div
                role="alert"
                className="rounded-lg border border-rose-500/40 bg-rose-950/50 px-3.5 py-2.5 text-sm text-rose-200"
              >
                {error}
              </div>
            )}

            <div>
              <label htmlFor="register-name" className="block text-sm font-medium text-slate-200">
                Full name <span className="text-slate-500">(optional)</span>
              </label>
              <input
                id="register-name"
                name="full_name"
                type="text"
                autoComplete="name"
                maxLength={255}
                disabled={submitting}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-sky-400 focus:ring-1 focus:ring-sky-400 focus:outline-none disabled:opacity-60"
                placeholder="Jane Doe"
              />
            </div>

            <div>
              <label htmlFor="register-email" className="block text-sm font-medium text-slate-200">
                Email address
              </label>
              <input
                id="register-email"
                name="email"
                type="email"
                autoComplete="email"
                required
                disabled={submitting}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-sky-400 focus:ring-1 focus:ring-sky-400 focus:outline-none disabled:opacity-60"
                placeholder="you@example.com"
              />
            </div>

            <div>
              <label
                htmlFor="register-password"
                className="block text-sm font-medium text-slate-200"
              >
                Password
              </label>
              <input
                id="register-password"
                name="password"
                type="password"
                autoComplete="new-password"
                required
                minLength={MIN_PASSWORD_LENGTH}
                maxLength={MAX_PASSWORD_LENGTH}
                disabled={submitting}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-sky-400 focus:ring-1 focus:ring-sky-400 focus:outline-none disabled:opacity-60"
                placeholder="At least 12 characters"
              />
            </div>

            <div>
              <label
                htmlFor="register-confirm"
                className="block text-sm font-medium text-slate-200"
              >
                Confirm password
              </label>
              <input
                id="register-confirm"
                name="confirm_password"
                type="password"
                autoComplete="new-password"
                required
                disabled={submitting}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-white placeholder-slate-500 focus:border-sky-400 focus:ring-1 focus:ring-sky-400 focus:outline-none disabled:opacity-60"
                placeholder="Re-enter your password"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? "Creating account..." : "Create account"}
            </button>
          </form>
        )}

        <p className="mt-4 flex flex-wrap items-center justify-center gap-1 text-center text-sm text-slate-400">
          <span>Already have an account?</span>
          <button
            type="button"
            onClick={onNavigateLogin}
            className="inline-flex min-h-[44px] items-center rounded-sm px-1.5 font-medium text-sky-400 hover:text-sky-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400"
          >
            Sign in
          </button>
        </p>
      </section>
    </main>
  );
}
