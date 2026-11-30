import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { login } from "../api/client";

const logoUrl = "/cpc-logo.png";

type LockScreenProps = {
  /** False while the engine is still starting; the form waits for it. */
  apiReady: boolean;
  status: string;
  onUnlocked: () => void;
};

/**
 * Launch gate: the app shows nothing else until the engine accepts the app password.
 * The password is checked by the engine (only its hash is stored there); the session
 * token it returns is kept in memory for this run of the app.
 */
export function LockScreen({ apiReady, status, onUnlocked }: LockScreenProps) {
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // The password was entered while the engine was still starting: unlock as soon as it's up.
  const [queued, setQueued] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!apiReady || !queued) return;
    setQueued(false);
    void unlock();
    // unlock reads the current password; this runs once when the engine becomes ready.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiReady, queued]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || password.length === 0) return;
    if (!apiReady) {
      setQueued(true);
      return;
    }
    void unlock();
  }

  async function unlock() {
    if (password.length === 0) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await login(password);
      if (result.ok) {
        setPassword("");
        onUnlocked();
        return;
      }
      setError(result.message);
      setPassword("");
      inputRef.current?.focus();
    } catch {
      setError("The engine isn't reachable yet. Wait a few seconds and try again.");
    } finally {
      setSubmitting(false);
    }
  }

  function trackCapsLock(event: KeyboardEvent<HTMLInputElement>) {
    setCapsLock(event.getModifierState?.("CapsLock") ?? false);
  }

  const message = error
    ? error
    : !apiReady
      ? status || "Starting engine…"
      : capsLock
        ? "Caps Lock is on."
        : "Enter the password to open the tool.";

  return (
    <section className="home-cover lock-screen" aria-label="Sign in">
      <div className="home-cover-grid" aria-hidden />
      <form className="lock-card" onSubmit={handleSubmit} noValidate>
        <img src={logoUrl} alt="CPC" className="lock-card-logo" />
        <div className="lock-card-title">
          <h1>Manpower</h1>
          <p>Optimization Tool</p>
        </div>

        <label htmlFor="app-password" className="lock-card-label">
          Password
        </label>
        <div className={`lock-card-field${error ? " lock-card-field--error" : ""}`}>
          <svg className="lock-card-field-icon" viewBox="0 0 20 20" fill="none" aria-hidden>
            <rect x="4" y="9" width="12" height="8" rx="2" stroke="currentColor" strokeWidth="1.5" />
            <path d="M7 9V6.5a3 3 0 1 1 6 0V9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
          <input
            id="app-password"
            ref={inputRef}
            type={showPassword ? "text" : "password"}
            autoComplete="current-password"
            spellCheck={false}
            value={password}
            disabled={submitting}
            aria-invalid={error ? true : undefined}
            aria-describedby="lock-card-message"
            onChange={(event) => {
              setPassword(event.target.value);
              if (error) setError(null);
              if (queued) setQueued(false);
            }}
            onKeyUp={trackCapsLock}
            onKeyDown={trackCapsLock}
          />
          <button
            type="button"
            className="lock-card-reveal"
            onClick={() => {
              setShowPassword((current) => !current);
              inputRef.current?.focus();
            }}
            aria-label={showPassword ? "Hide password" : "Show password"}
            aria-pressed={showPassword}
          >
            {showPassword ? "Hide" : "Show"}
          </button>
        </div>

        <p
          id="lock-card-message"
          className={`lock-card-message${error ? " lock-card-message--error" : capsLock && apiReady ? " lock-card-message--warn" : ""}`}
          role={error ? "alert" : "status"}
        >
          {message}
        </p>

        {/* While the engine starts, a typed password can still be submitted: it is checked as
            soon as the engine is ready. */}
        <button
          type="submit"
          className="lock-card-submit"
          disabled={submitting || queued || password.length === 0}
        >
          {submitting ? (
            <>
              <span className="spinner" /> Checking…
            </>
          ) : queued ? (
            <>
              <span className="spinner" /> Unlocking when ready…
            </>
          ) : !apiReady && password.length === 0 ? (
            <>
              <span className="spinner" /> Starting engine…
            </>
          ) : (
            "Unlock"
          )}
        </button>
      </form>
    </section>
  );
}
