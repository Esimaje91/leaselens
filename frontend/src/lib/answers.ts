/** Plain helpers for answers: verdict wording, source numbering, and copying as text. */
import type { Answer, Citation, Statement } from '../api/client'
import { whereInLease } from './quotes'

export const VERDICT: Record<Answer['status'], string> = {
  answered: 'The lease answers this.',
  partially_answered: 'The lease answers part of this.',
  not_in_lease: 'The lease doesn’t address this.',
}

/** Every cited sentence once, numbered in order of first citation. */
export function numberSources(statements: Statement[]): Map<string, { n: number; c: Citation }> {
  const sources = new Map<string, { n: number; c: Citation }>()
  for (const s of statements) {
    for (const c of s.citations) {
      if (!sources.has(c.sentence_id)) sources.set(c.sentence_id, { n: sources.size + 1, c })
    }
  }
  return sources
}

export function answerAsText(question: string, answer: Answer): string {
  const sources = numberSources(answer.statements)
  const lines = [question, '', VERDICT[answer.status]]
  for (const s of answer.statements) {
    const marks = s.citations.map((c) => `[${sources.get(c.sentence_id)?.n}]`).join('')
    if (s.kind === 'explanation') lines.push(`LeaseLens: ${s.text}`)
    else if (!s.verified) lines.push(`Couldn’t verify against the lease: ${s.text}`)
    else lines.push(`${s.text} ${marks}`.trim())
  }
  if (sources.size) {
    lines.push('', 'Sources:')
    for (const { n, c } of sources.values()) {
      lines.push(`[${n}] “${c.text.split(/\s+/).join(' ')}” (${whereInLease(c)})`)
    }
  }
  lines.push('', answer.disclaimer)
  return lines.join('\n')
}
