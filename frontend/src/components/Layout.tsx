import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { HealthProvider } from '../lib/health'
import { HealthBanner } from './HealthBanner'
import { ThemeToggle } from './ThemeToggle'

/** The frame of every page: header, content, and the always-visible disclaimer. */
export function Layout({ children }: { children: ReactNode }) {
  return (
    <HealthProvider>
      <Frame>{children}</Frame>
    </HealthProvider>
  )
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-screen flex-col bg-bg text-ink">
      <header className="flex items-center gap-4 bg-surface px-6 py-2 shadow-[0_1px_0_var(--color-line)]">
        <Link to="/" className="font-lease text-2xl font-semibold tracking-tight hover:text-accent">
          LeaseLens
        </Link>
        <span className="text-sm text-muted">Your lease, explained in plain words</span>
        <div className="ml-auto flex items-center gap-4">
          <span className="flex items-center gap-1.5 text-sm text-muted">
            <LockIcon />
            Files stay on this computer
          </span>
          <ThemeToggle />
        </div>
      </header>
      <HealthBanner />
      <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      <footer
        role="note"
        className="bg-surface px-6 py-2 text-sm text-muted shadow-[0_-1px_0_var(--color-line)]"
      >
        LeaseLens explains what your lease says. It is not legal advice. For decisions about your
        tenancy, talk to a tenant rights group, legal aid or a lawyer.
      </footer>
    </div>
  )
}

function LockIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="14" height="14" fill="currentColor">
      <path d="M7 10V7a5 5 0 0 1 10 0v3h1a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h1Zm2 0h6V7a3 3 0 0 0-6 0v3Z" />
    </svg>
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
