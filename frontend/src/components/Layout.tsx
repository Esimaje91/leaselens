import type { ReactNode } from 'react'
import { Link } from 'react-router'

/** The frame of every page: header, content, and the always-visible disclaimer. */
export function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-screen flex-col bg-slate-50 text-slate-900">
      <header className="flex items-center gap-4 border-b border-slate-200 bg-white px-6 py-3">
        <Link to="/" className="text-lg font-semibold tracking-tight">
          LeaseLens
        </Link>
        <span className="text-sm text-slate-500">Understand your residential lease</span>
      </header>
      <main className="min-h-0 flex-1">{children}</main>
      <footer
        role="note"
        className="border-t border-slate-200 bg-white px-6 py-2 text-xs text-slate-600"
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
      className="flex items-start gap-3 rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
    >
      <span className="flex-1">{message}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss} className="font-medium" aria-label="Dismiss">
          ✕
        </button>
      )}
    </div>
  )
}
