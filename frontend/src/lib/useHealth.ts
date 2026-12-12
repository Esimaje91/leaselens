/** Shared health state (see HealthProvider in health.tsx). */
import { createContext, useContext } from 'react'

export interface Health {
  /** What's wrong with the server, if it isn't responding. */
  serverProblem: string | null
  /** What's wrong with the local AI, if it can't answer (e.g. "Open the Ollama app."). */
  aiProblem: string | null
  checking: boolean
  recheck: () => void
}

export const HealthContext = createContext<Health>({
  serverProblem: null,
  aiProblem: null,
  checking: false,
  recheck: () => {},
})

export function useHealth(): Health {
  return useContext(HealthContext)
}
