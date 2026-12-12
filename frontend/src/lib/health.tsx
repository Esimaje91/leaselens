/**
 * Whether the server and the local AI are working, checked every minute and when the window
 * regains focus. Shared, so the banner and the question box agree.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react'

import { ApiError, api } from '../api/client'
import { HealthContext, type Health } from './useHealth'

const RECHECK_MS = 60_000

type Problems = Pick<Health, 'serverProblem' | 'aiProblem'>

async function checkHealth(): Promise<Problems> {
  try {
    const ready = await api.readiness()
    return {
      serverProblem: null,
      aiProblem:
        ready.llm.status === 'unavailable'
          ? (ready.llm.detail ?? 'The local AI is unavailable.')
          : null,
    }
  } catch (e) {
    return {
      serverProblem: e instanceof ApiError ? e.message : 'LeaseLens is not responding.',
      aiProblem: null,
    }
  }
}

export function HealthProvider({ children }: { children: ReactNode }) {
  const [problems, setProblems] = useState<Problems>({ serverProblem: null, aiProblem: null })
  const [checking, setChecking] = useState(false)

  const recheck = useCallback(() => {
    setChecking(true)
    void checkHealth()
      .then(setProblems)
      .finally(() => setChecking(false))
  }, [])

  useEffect(() => {
    let cancelled = false
    const quietly = () => void checkHealth().then((p) => !cancelled && setProblems(p))
    quietly()
    const timer = window.setInterval(quietly, RECHECK_MS)
    window.addEventListener('focus', quietly)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.removeEventListener('focus', quietly)
    }
  }, [])

  return (
    <HealthContext.Provider value={{ ...problems, checking, recheck }}>
      {children}
    </HealthContext.Provider>
  )
}
