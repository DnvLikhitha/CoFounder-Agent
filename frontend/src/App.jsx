import { lazy, Suspense } from 'react'
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom'
import { HistoryPage } from './HistoryPage.jsx'
import { NewRunPage } from './NewRunPage.jsx'
import { Workspace } from './Workspace.jsx'
import { createClient } from './lib/client.js'

const client = createClient()
const RunPage = lazy(() => import('./RunPage.jsx'))

export default function App() {
  return (
    <BrowserRouter>
      <Workspace>
        <Routes>
          <Route path="/" element={<NewRunPage client={client} />} />
          <Route path="/history" element={<HistoryPage client={client} />} />
          <Route path="/run/:runId" element={
            <Suspense fallback={<p className="loading-state" role="status">Loading run…</p>}><RunPage client={client} /></Suspense>
          } />
          <Route path="*" element={<section className="panel empty-state">
            <h1>Page unavailable</h1><Link className="button primary" to="/">Start a run</Link>
          </section>} />
        </Routes>
      </Workspace>
    </BrowserRouter>
  )
}
