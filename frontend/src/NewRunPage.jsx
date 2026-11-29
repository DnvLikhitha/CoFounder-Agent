import { ArrowDown, ArrowRight, ChartNoAxesCombined, FileText, GitBranch, ListChecks, ScanSearch, Workflow } from 'lucide-react'
import { InputForm } from './InputForm.jsx'

const stages = [
  [ScanSearch, 'Research in parallel', 'Market, competitors, and customers inform the plan.'],
  [ListChecks, 'Review pricing', 'Approve or request changes before forecasts begin.'],
  [FileText, 'Explore and export', 'Read the agent results and download your plan.'],
]

const outputs = [
  [ScanSearch, 'Market and competition', 'Market sizing, customer personas, and a competitor comparison.'],
  [ChartNoAxesCombined, 'Strategy and forecasts', 'A product roadmap, a business model, and projections based on approved prices.'],
  [FileText, 'Investor materials', 'An executive summary and a pitch deck, with PDF, Markdown, and PowerPoint exports.'],
]

export function NewRunPage({ client }) {
  return <div className="new-run-page">
    <section className="launch-hero" aria-labelledby="launch-title">
      <div className="hero-copy">
        <p className="hero-kicker"><Workflow size={16} aria-hidden="true" /> Startup planning workspace</p>
        <h1 id="launch-title">Turn an idea into<br className="hero-break" /> a startup plan.</h1>
        <p>Describe a problem. Specialized agents research the market, build your strategy, and pause for your pricing approval.</p>
        <a className="hero-link" href="#run-input" onClick={(event) => {
          const field = document.getElementById('problem')
          if (!field) return
          event.preventDefault()
          field.focus({ preventScroll: true })
          field.scrollIntoView({ block: 'center' })
        }}>Start a run <ArrowDown size={15} aria-hidden="true" /></a>
      </div>
      <figure className="hero-graph" aria-label="Workflow overview. After refining the idea, market and competitor research can run in parallel. The workflow pauses for pricing review before forecasting and investor materials.">
        <div className="hero-graph-inner" aria-hidden="true">
          <span className="graph-node graph-root"><Workflow /> Refined idea</span>
          <div className="graph-split"><span className="graph-node"><ScanSearch /> Market research</span><span className="graph-node"><GitBranch /> Competitors</span></div>
          <span className="graph-node graph-review"><ListChecks /> Pricing review</span>
          <span className="graph-output"><ArrowRight /> Financials and investor materials</span>
        </div>
      </figure>
    </section>
    <div className="launch-grid">
      <section className="panel composer" id="run-input" aria-labelledby="composer-heading">
        <div className="composer-header">
          <span className="feature-icon"><Workflow aria-hidden="true" /></span>
          <div><h2 id="composer-heading">Start a new run</h2><p className="muted">Give the agents a problem to investigate.</p></div>
        </div>
        <InputForm client={client} />
      </section>
      <section className="panel workflow-guide" aria-labelledby="workflow-heading">
        <h2 id="workflow-heading">How it works</h2>
        <ol>{stages.map(([Icon, title, description]) => <li key={title}>
          <span className="guide-icon"><Icon aria-hidden="true" /></span>
          <div><h3>{title}</h3><p>{description}</p></div>
        </li>)}</ol>
      </section>
    </div>
    <section className="plan-contents" aria-labelledby="plan-contents-heading">
      <h2 id="plan-contents-heading">What your plan includes</h2>
      <div className="feature-grid">{outputs.map(([Icon, title, description]) => <article key={title}>
        <Icon aria-hidden="true" /><h3>{title}</h3><p>{description}</p>
      </article>)}</div>
    </section>
  </div>
}
