import { lazy, Suspense } from 'react'
import { createBrowserRouter, RouterProvider } from 'react-router'

import { Layout } from './components/Layout'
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
        <Suspense fallback={<p className="p-6 text-slate-500">Loading…</p>}>
          <LeasePage />
        </Suspense>
      </Layout>
    ),
  },
])

export default function App() {
  return <RouterProvider router={router} />
}
