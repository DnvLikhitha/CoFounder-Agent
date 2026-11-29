import { ArtifactContent } from './ArtifactContent.jsx'
import { FileText, LibraryBig } from 'lucide-react'
import { CopyButton } from './CopyButton.jsx'

function safeUrl(value) {
  try {
    const url = new URL(value)
    if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch {
    return null
  }
  return null
}

function claimLabel(path) {
  return path.split('/').slice(1).map((part) => /^\d+$/.test(part) ? Number(part) + 1 :
    part.replaceAll('~1', '/').replaceAll('~0', '~').replaceAll('_', ' ')).join(' › ')
}

export function AgentResult({ step }) {
  const sources = (step.sources ?? []).filter(({ url }) => safeUrl(url))
  return (
    <>
      {step.warnings?.map((warning) => <p key={warning} className="notice">{warning}</p>)}
      <ArtifactContent kind={step.id} content={step.content} />
      {sources.length > 0 && (
        <section className="evidence-list" aria-label="Research sources">
          <h3>Research sources</h3>
          <ul>
            {sources.map((source) => (
              <li key={source.url}>
                <a href={safeUrl(source.url)} target="_blank" rel="noreferrer">{source.title || source.url}</a>
                {source.date && <span className="muted"> · {source.date}</span>}
                {source.snippet && <p>{source.snippet}</p>}
                {step.citations?.filter(({ source_url }) => source_url === source.url).map(({ claim_path }) => (
                  <p className="muted" key={claim_path}>Cited for {claimLabel(claim_path)}</p>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

export function OutputSection({ steps, selected, select, headingRef }) {
  const results = steps.filter((step) => step.content != null)
  const current = results.find((step) => step.id === selected) ??
    results.find((step) => step.id === 'executive_summary') ?? results.at(-1)
  return (
    <section className="panel output" aria-labelledby="output-heading">
      <div className="section-heading"><h2 id="output-heading" tabIndex={-1} ref={headingRef}><FileText size={18} aria-hidden="true" /> Startup plan results</h2></div>
      {current ? <>
        <div className="result-toolbar">
          <div className="result-selector">
            <label htmlFor="agent-result">Agent result</label>
            <select id="agent-result" className="input-surface" value={current.id} onChange={(event) => select(event.target.value)}>
              {results.map((step) => <option key={step.id} value={step.id}>{step.label}</option>)}
            </select>
          </div>
          {selected && <button className="follow-button" onClick={() => select(null)}>Follow new results</button>}
        </div>
        <div className="result-heading">
          <h3>{current.label}</h3>
          <CopyButton key={current.id} value={typeof current.content === 'string' ? current.content : JSON.stringify(current.content, null, 2)} />
        </div>
        <AgentResult step={current} />
      </> : <div className="empty-state"><span className="feature-icon"><LibraryBig aria-hidden="true" /></span>
        <p className="muted">Accepted results appear here as agents finish.</p></div>}
    </section>
  )
}
