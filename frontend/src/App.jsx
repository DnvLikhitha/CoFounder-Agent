import { Component, lazy, Suspense } from 'react'
import { BrowserRouter, Link, Route, Routes, useParams } from 'react-router-dom'
import { HistoryPage } from './HistoryPage.jsx'
import { NewRunPage } from './NewRunPage.jsx'
import { Workspace } from './Workspace.jsx'
import { createClient } from './lib/client.js'

const client = createClient()
const RunPage = lazy(() => import('./RunPage.jsx'))

class RunPageBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return <section className="panel empty-state">
      <h1>Could not load the startup plan</h1>
      <p role="alert">Reload the page to try again.</p>
      <button className="primary" onClick={() => window.location.reload()}>Reload page</button>
    </section>
  }
}

function RunRoute() {
  const { runId } = useParams()
  return <RunPageBoundary key={runId}>
    <Suspense fallback={<p className="loading-state" role="status">Loading run…</p>}>
      <RunPage client={client} />
    </Suspense>
  </RunPageBoundary>
}

export default function App() {
  return (
    <BrowserRouter>
      <Workspace>
        <Routes>
          <Route path="/" element={<NewRunPage client={client} />} />
          <Route path="/history" element={<HistoryPage client={client} />} />
          <Route path="/run/:runId" element={<RunRoute />} />
          <Route path="*" element={<section className="panel empty-state">
            <h1>Page unavailable</h1><Link className="button primary" to="/">Start a run</Link>
          </section>} />
        </Routes>
      </Workspace>
    </BrowserRouter>
  )
}
