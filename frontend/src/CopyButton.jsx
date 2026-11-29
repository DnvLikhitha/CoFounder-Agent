import { Check, Copy } from 'lucide-react'
import { useState } from 'react'

export function CopyButton({ value, label = 'Copy result' }) {
  const [status, setStatus] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setStatus('Copied to clipboard')
    } catch {
      setStatus('Could not copy automatically. Select and copy the text instead.')
    }
  }
  return <div className="copy-control">
    <button type="button" className="copy-button" onClick={copy}>
      {status === 'Copied to clipboard' ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
      {label}
    </button>
    {status && <span role="status">{status}</span>}
  </div>
}
