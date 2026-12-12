import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'

import { THEME_KEY, ThemeToggle } from '../components/ThemeToggle'

afterEach(() => {
  localStorage.clear()
  document.documentElement.dataset.theme = 'light'
})

describe('ThemeToggle', () => {
  it('switches the theme and remembers the choice', async () => {
    document.documentElement.dataset.theme = 'light'
    render(<ThemeToggle />)
    const toggle = screen.getByRole('switch', { name: 'Dark theme' })
    expect(toggle).toHaveAttribute('aria-checked', 'false')

    await userEvent.click(toggle)

    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(localStorage.getItem(THEME_KEY)).toBe('dark')
  })

  it('starts from the theme already applied before first paint', () => {
    document.documentElement.dataset.theme = 'dark'
    render(<ThemeToggle />)
    expect(screen.getByRole('switch', { name: 'Dark theme' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
  })
})
