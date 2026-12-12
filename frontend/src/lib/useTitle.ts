import { useEffect } from 'react'

/** Name the current page in the browser tab: "<title> – LeaseLens". */
export function useTitle(title: string | null) {
  useEffect(() => {
    document.title = title ? `${title} – LeaseLens` : 'LeaseLens'
  }, [title])
}
