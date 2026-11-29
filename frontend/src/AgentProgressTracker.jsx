import { Activity, CircleAlert, CircleCheck, CircleMinus, Dot, LoaderCircle, Workflow } from 'lucide-react'

const labels = {
  pending: 'Waiting', running: 'Running', retrying: 'Retrying', awaiting_review: 'Pricing review',
  succeeded: 'Completed', partial: 'Partial results', failed: 'Failed', skipped: 'Skipped',
  interrupted: 'Interrupted', archived: 'Saved run',
}

export function Status({ status }) {
  const icons = { succeeded: CircleCheck, running: Activity, retrying: Activity, failed: CircleAlert,
    skipped: CircleMinus, partial: CircleAlert }
  const Icon = icons[status] || Dot
  return <span className={`status status-${status}`}><Icon size={13} aria-hidden="true" />{labels[status] || status}</span>
}

export function AgentProgressTracker({ steps, selected, select }) {
  const finished = steps.filter(({ status }) => ['succeeded', 'failed', 'skipped'].includes(status)).length
  const running = steps.filter(({ status }) => status === 'running').length
  return (
    <section className="panel progress" aria-labelledby="progress-heading">
      <div className="section-heading"><h2 id="progress-heading"><Workflow size={18} aria-hidden="true" /> Agent progress</h2></div>
      <div className="progress-summary">
        <p>{finished} of {steps.length} agents finished</p>
        {running > 0 && <p className="activity-text"><LoaderCircle size={13} className="spinner" aria-hidden="true" /> {running} running{running > 1 ? ' in parallel' : ''}</p>}
      </div>
      {steps.length > 0 && <progress aria-label="Agents finished" value={finished} max={steps.length} />}
      {Object.entries(Object.groupBy(steps, (step) => step.phase)).map(([phase, entries]) => (
        <div key={phase} className="phase">
          <h3>{phase}</h3>
          <ul className="steps">
            {entries.map((step) => (
              <li key={step.id} className={step.id === selected ? 'selected-step' : undefined}>
                <div className="step-row">
                  {step.content == null ? <span>{step.label}</span> :
                    <button className="step-link" aria-pressed={step.id === selected} onClick={() => select(step.id)}>{step.label}</button>}
                  <Status status={step.status} />
                </div>
                {step.content == null && step.warnings?.map((warning) => <p key={warning} className="muted">{warning}</p>)}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  )
}
