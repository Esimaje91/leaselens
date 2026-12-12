import { useEffect, useState } from 'react'

import { ApiError, api } from '../api/client'

const RECHECK_MS = 60_000

/**
 * A quiet banner when part of LeaseLens can't work right now (server down, local AI not running),
 * saying what to do. Rechecks every minute and when the window regains focus.
 */
export function HealthBanner() {
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    async function check() {
      let next: string | null = null
      try {
        const ready = await api.readiness()
        if (ready.llm.status === 'unavailable') {
          next = `${ready.llm.detail ?? 'The local AI is unavailable.'} Summaries and questions need it; reading and searching still work.`
        }
      } catch (e) {
        next = e instanceof ApiError ? e.message : 'LeaseLens is not responding.'
      }
      if (!cancelled) setProblem(next)
    }
    void check()
    const timer = window.setInterval(() => void check(), RECHECK_MS)
    window.addEventListener('focus', check)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.removeEventListener('focus', check)
    }
  }, [])

  if (!problem) return null
  return (
    <div role="status" className="bg-danger-soft px-6 py-2 text-danger">
      {problem}
    </div>
  )
}
