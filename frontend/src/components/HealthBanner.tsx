/**
 * A banner when part of LeaseLens can't work right now, saying what still works and what to do.
 */
import { useState } from 'react'

import { useHealth } from '../lib/useHealth'

export function HealthBanner() {
  const { serverProblem, aiProblem, checking, recheck } = useHealth()
  const [help, setHelp] = useState(false)
  if (!serverProblem && !aiProblem) return null
  return (
    <div role="status" className="bg-danger-soft px-6 py-1 text-danger">
      <div className="flex flex-wrap items-center gap-x-4">
        <p className="flex-1 py-2">
          {serverProblem ?? (
            <>
              <span className="font-bold">The local AI isn’t running.</span> You can still read the
              lease and your saved summary. Asking and summarising need it.
            </>
          )}
        </p>
        {aiProblem && (
          <button
            type="button"
            aria-expanded={help}
            onClick={() => setHelp((h) => !h)}
            className="min-h-11 font-bold underline underline-offset-2"
          >
            How to start it
          </button>
        )}
        <button
          type="button"
          onClick={recheck}
          disabled={checking}
          className="min-h-11 rounded-[var(--radius-sm)] bg-accent px-4 font-bold text-on-accent hover:bg-accent-strong disabled:opacity-50"
        >
          {checking ? 'Checking…' : 'Check again'}
        </button>
      </div>
      {help && aiProblem && <p className="pb-2 text-ink">{aiProblem}</p>}
    </div>
  )
}
