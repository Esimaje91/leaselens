import { describe, expect, it } from 'vitest'

import { pageRanges, toBox } from '../lib/citations'

describe('pageRanges', () => {
  it('returns one range for a span on a single page', () => {
    const span = { page_start: 3, start_offset: 10, page_end: 3, end_offset: 42 }
    expect(pageRanges(span, { 3: 100 })).toEqual([{ page: 3, start: 10, end: 42 }])
  })

  it('splits a span across pages, covering whole middle pages', () => {
    const span = { page_start: 1, start_offset: 80, page_end: 3, end_offset: 5 }
    expect(pageRanges(span, { 1: 100, 2: 50, 3: 70 })).toEqual([
      { page: 1, start: 80, end: 100 },
      { page: 2, start: 0, end: 50 },
      { page: 3, start: 0, end: 5 },
    ])
  })

  it('skips empty ranges (a span ending at the very start of a page)', () => {
    const span = { page_start: 1, start_offset: 90, page_end: 2, end_offset: 0 }
    expect(pageRanges(span, { 1: 100, 2: 50 })).toEqual([{ page: 1, start: 90, end: 100 }])
  })
})

describe('toBox', () => {
  it('scales PDF points to CSS pixels, with padding', () => {
    expect(toBox({ x0: 100, y0: 200, x1: 150, y1: 212 }, 2, 1)).toEqual({
      left: 199,
      top: 399,
      width: 102,
      height: 26,
    })
  })
})
