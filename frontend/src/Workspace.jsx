import { useEffect, useState } from 'react'
import { Clock3, Layers3, Moon, PanelLeftClose, PanelLeftOpen, Plus, Sun } from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router-dom'

export function Workspace({ children }) {
  const { pathname } = useLocation()
  const [collapsed, setCollapsed] = useState(false)
  const [choice, setChoice] = useState(() => {
    try {
      const saved = localStorage.getItem('cofounder-theme')
      return saved === 'light' || saved === 'dark' ? saved : null
    } catch {
      return null
    }
  })
  const [systemDark, setSystemDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches)
  const dark = choice ? choice === 'dark' : systemDark

  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)')
    const change = (event) => setSystemDark(event.matches)
    media.addEventListener('change', change)
    return () => media.removeEventListener('change', change)
  }, [])
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  }, [dark])

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname])

  function toggleTheme() {
    const next = dark ? 'light' : 'dark'
    setChoice(next)
    try { localStorage.setItem('cofounder-theme', next) } catch { /* This session still uses the selected theme. */ }
  }

  const section = pathname === '/' ? 'New run' : pathname === '/history' ? 'History' :
    pathname.startsWith('/run/') ? 'Startup plan' : 'Page unavailable'
  const ThemeIcon = dark ? Sun : Moon
  const CollapseIcon = collapsed ? PanelLeftOpen : PanelLeftClose
  const sidebarLabel = collapsed ? 'Expand sidebar' : 'Collapse sidebar'
  const themeLabel = dark ? 'Switch to light theme' : 'Switch to dark theme'
  return (
    <div className={`workspace${collapsed ? ' is-collapsed' : ''}`}>
      <a className="skip-link" href="#main" onClick={(event) => {
        event.preventDefault()
        document.getElementById('main')?.focus()
      }}>Skip to content</a>
      <aside className="sidebar">
        <Link className="brand" to="/" aria-label="CoFounder Agent home">
          <span className="brand-mark"><Layers3 size={19} aria-hidden="true" /></span>
          <span className="brand-text">CoFounder<span>Agent</span></span>
        </Link>
        <div className="sidebar-group">
          <span className="nav-heading">Workspace</span>
          <nav aria-label="Main navigation" className="sidebar-nav">
            <NavLink end to="/" aria-label="New run" title="New run"><Plus aria-hidden="true" /><span>New run</span></NavLink>
            <NavLink to="/history" aria-label="History" title="History"><Clock3 aria-hidden="true" /><span>History</span></NavLink>
          </nav>
        </div>
        <button type="button" className="side-toggle icon-button" aria-label={sidebarLabel} title={sidebarLabel}
          aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}>
          <CollapseIcon aria-hidden="true" /><span>{sidebarLabel}</span>
        </button>
      </aside>
      <div className="workspace-main">
        <header className="topbar">
          <div className="breadcrumbs"><span>Workspace</span><span aria-hidden="true">/</span><strong>{section}</strong></div>
          <button type="button" className="icon-button theme-toggle" onClick={toggleTheme}
            aria-label={themeLabel} title={themeLabel}><ThemeIcon aria-hidden="true" /></button>
        </header>
        <main id="main" tabIndex={-1} className="page">{children}</main>
      </div>
    </div>
  )
}
