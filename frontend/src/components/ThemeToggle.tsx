/**
 * Light or dark theme. Follows the system setting until the user chooses; the choice is kept in
 * localStorage. index.html applies it before first paint, so this only changes it.
 */
import { useEffect, useState } from 'react'

export const THEME_KEY = 'leaselens-theme'
type Theme = 'light' | 'dark'

function current(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
}

function apply(theme: Theme) {
  document.documentElement.dataset.theme = theme
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(current)

  // Until the user chooses, follow changes to the system setting.
  useEffect(() => {
    const media = window.matchMedia?.('(prefers-color-scheme: dark)')
    if (!media) return
    const onChange = (e: MediaQueryListEvent) => {
      if (localStorage.getItem(THEME_KEY)) return
      const next = e.matches ? 'dark' : 'light'
      apply(next)
      setTheme(next)
    }
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  function toggle() {
    const next = theme === 'dark' ? 'light' : 'dark'
    apply(next)
    setTheme(next)
    try {
      localStorage.setItem(THEME_KEY, next)
    } catch {
      // Private mode: the theme still changes for this visit.
    }
  }

  const dark = theme === 'dark'
  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      onClick={toggle}
      className="flex min-h-11 items-center gap-2 text-sm text-muted transition-colors duration-150 hover:text-ink"
    >
      Dark theme
      <span
        aria-hidden
        className={`relative inline-block h-6 w-10 rounded-full transition-colors duration-200 ${dark ? 'bg-accent' : 'bg-field'}`}
      >
        <span
          className={`absolute top-1 left-1 size-4 rounded-full bg-surface transition-transform duration-200 ${dark ? 'translate-x-4' : ''}`}
        />
      </span>
    </button>
  )
}
