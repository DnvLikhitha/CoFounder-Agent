import { BrowserRouter, Link, NavLink, Route, Routes } from 'react-router-dom'
import { HistoryPage } from './HistoryPage.jsx'
import { InputForm } from './InputForm.jsx'
import RunPage from './RunPage.jsx'
import { createClient } from './lib/client.js'

const client = createClient()

export default function App() {
  return (
    <BrowserRouter>
      <a className="skip-link" href="#main" onClick={(event) => {
        event.preventDefault()
        document.getElementById('main')?.focus()
      }}>Skip to content</a>
      <header className="site-header">
        <div className="site-header-inner">
          <Link className="brand" to="/"><span aria-hidden="true">C</span> CoFounder Agent</Link>
          <nav aria-label="Main navigation">
            <NavLink end to="/">New run</NavLink>
            <NavLink to="/history">History</NavLink>
          </nav>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="page">
        <Routes>
          <Route path="/" element={
            <section className="narrow">
              <h1>Build your startup plan</h1>
              <p className="muted">Describe the problem you want to solve. The agents will research it, develop a plan, and pause for your pricing review.</p>
              <InputForm client={client} />
            </section>
          } />
          <Route path="/history" element={<HistoryPage client={client} />} />
          <Route path="/run/:runId" element={<RunPage client={client} />} />
          <Route path="*" element={<p>Page unavailable. <Link to="/">Start a run</Link></p>} />
        </Routes>
      </main>
    </BrowserRouter>
  )
}
