import { lazy, Suspense } from 'react'
import { createBrowserRouter, Link, RouterProvider } from 'react-router'

import { Layout } from './components/Layout'
import { useTitle } from './lib/useTitle'
import { HomePage } from './pages/HomePage'

// The lease page pulls in pdf.js (large); load it only when a lease is opened.
const LeasePage = lazy(() => import('./pages/LeasePage').then((m) => ({ default: m.LeasePage })))

const router = createBrowserRouter([
  {
    path: '/',
    element: (
      <Layout>
        <HomePage />
      </Layout>
    ),
  },
  {
    path: '/leases/:id',
    element: (
      <Layout>
        <Suspense fallback={<p className="p-6 text-muted">Loading…</p>}>
          <LeasePage />
        </Suspense>
      </Layout>
    ),
  },
  {
    path: '*',
    element: (
      <Layout>
        <NotFound />
      </Layout>
    ),
  },
])

function NotFound() {
  useTitle('Page not found')
  return (
    <div className="mx-auto max-w-xl space-y-3 p-10">
      <h1 className="font-lease text-3xl">There’s no page here.</h1>
      <p className="text-muted">The link may be old, or the lease may have been deleted.</p>
      <Link to="/" className="text-accent underline underline-offset-4">
        Go to your leases
      </Link>
    </div>
  )
}

export default function App() {
  return <RouterProvider router={router} />
}
