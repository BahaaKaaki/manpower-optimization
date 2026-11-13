import { type FormEvent, useEffect, useRef, useState } from "react";

import { changePassword, fetchSessionInfo } from "../api/client";

const MIN_LENGTH = 10;

type Props = {
  open: boolean;
  onClose: () => void;
};

/**
 * Change the app password from inside the tool, so a new installer isn't needed. The engine
 * checks the current password, stores only the new one's hash, and signs out other sessions.
 * Web deployments whose password is set by the server (MANPOWER_PASSWORD_HASH) say so instead.
 */
export function ChangePasswordDialog({ open, onClose }: Props) {
  const [canChange, setCanChange] = useState<boolean | null>(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const firstField = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setCurrent("");
    setNext("");
    setConfirm("");
    setError(null);
    setDone(false);
    setCanChange(null);
    let cancelled = false;
    void fetchSessionInfo()
      .then((info) => {
        if (!cancelled) setCanChange(info.canChangePassword);
      })
      .catch(() => {
        if (!cancelled) setCanChange(true);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (open && canChange) firstField.current?.focus();
  }, [open, canChange]);

  useEffect(() => {
    if (!open) return;
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, onClose]);

  if (!open) return null;

  const problem =
    next.length > 0 && next.length < MIN_LENGTH
      ? `Use at least ${MIN_LENGTH} characters.`
      : confirm.length > 0 && confirm !== next
        ? "The two new passwords don't match."
        : null;
  const ready = current.length > 0 && next.length >= MIN_LENGTH && confirm === next && !submitting;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ready) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await changePassword(current, next);
      if (result.ok) {
        setDone(true);
      } else {
        setError(result.message);
      }
    } catch {
      setError("The engine isn't reachable. Try again in a moment.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="change-password-title"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="modal-head">
          <h2 id="change-password-title">Change the app password</h2>
          <button type="button" className="user-guide-close" onClick={onClose} aria-label="Close">
            <svg viewBox="0 0 16 16" fill="none" aria-hidden>
              <path d="M4 4l8 8m0-8l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </button>
        </div>

        {canChange === null ? (
          <p className="modal-text">Checking…</p>
        ) : !canChange ? (
          <p className="modal-text">
            This installation's password is set by the server administrator, so it can't be changed
            here. Ask them to update it.
          </p>
        ) : done ? (
          <>
            <p className="modal-text modal-text--success">
              Password changed. Use the new one the next time you unlock the tool. Anyone else who had
              the tool open has been signed out.
            </p>
            <div className="modal-actions">
              <button type="button" className="btn btn-primary" onClick={onClose}>
                Done
              </button>
            </div>
          </>
        ) : (
          <form className="modal-form" onSubmit={(event) => void handleSubmit(event)} noValidate>
            <p className="modal-text">
              Everyone who uses this computer's copy of the tool will need the new password. It must
              have at least {MIN_LENGTH} characters.
            </p>
            <label className="modal-field">
              <span>Current password</span>
              <input
                ref={firstField}
                type="password"
                autoComplete="current-password"
                value={current}
                onChange={(event) => setCurrent(event.target.value)}
              />
            </label>
            <label className="modal-field">
              <span>New password</span>
              <input
                type="password"
                autoComplete="new-password"
                value={next}
                onChange={(event) => setNext(event.target.value)}
              />
            </label>
            <label className="modal-field">
              <span>Repeat the new password</span>
              <input
                type="password"
                autoComplete="new-password"
                value={confirm}
                onChange={(event) => setConfirm(event.target.value)}
              />
            </label>
            {error || problem ? (
              <p className="modal-text modal-text--error" role="alert">
                {error ?? problem}
              </p>
            ) : null}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={!ready}>
                {submitting ? (
                  <>
                    <span className="spinner" /> Saving…
                  </>
                ) : (
                  "Change password"
                )}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
