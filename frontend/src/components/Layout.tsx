import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { HealthBanner } from './HealthBanner'
import { ThemeToggle } from './ThemeToggle'

/** The frame of every page: header, content, and the always-visible disclaimer. */
export function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-screen flex-col bg-bg text-ink">
      <header className="flex items-center gap-4 bg-surface px-6 py-2 shadow-[0_1px_0_var(--color-line)]">
        <Link to="/" className="font-lease text-2xl font-semibold tracking-tight hover:text-accent">
          LeaseLens
        </Link>
        <span className="text-sm text-muted">Read your lease with someone beside you</span>
        <div className="ml-auto">
          <ThemeToggle />
        </div>
      </header>
      <HealthBanner />
      <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      <footer
        role="note"
        className="bg-surface px-6 py-2 text-sm text-muted shadow-[0_-1px_0_var(--color-line)]"
      >
        LeaseLens explains what your lease says. It is not legal advice; whether a term is allowed
        depends on the law where you live. For advice, contact a lawyer or a tenant-rights
        organization.
      </footer>
    </div>
  )
}

/** A visible error message; ``onDismiss`` adds a close button. */
export function ErrorMessage({ message, onDismiss }: { message: string; onDismiss?: () => void }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-[var(--radius-sm)] bg-danger-soft px-4 py-3 text-danger"
    >
      <span className="flex-1">{message}</span>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="-m-2 min-h-11 min-w-11 font-bold"
          aria-label="Dismiss"
        >
          ✕
        </button>
      )}
    </div>
  )
}
