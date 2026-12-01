import { useCallback, useEffect, useRef, useState } from 'react'
import {
  AlertOctagon,
  ChevronRight,
  Command,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  ShieldCheck,
  X,
} from 'lucide-react'
import {
  api,
  appendTelemetrySample,
  connectTelemetry,
  formatBytes,
  formatPct,
  getError,
  json,
  openConnection,
} from './api'
import { StatusPill } from './components/UiPrimitives'
import { ALL_PAGES, NAV_SECTIONS } from './navigation'
import { BrainPage } from './pages/BrainPage'
import { CommandCentrePage } from './pages/CommandCentrePage'
import { CorporationBridgePage } from './pages/CorporationBridgePage'
import { FailureIntelligencePage } from './pages/FailureIntelligencePage'
import { HardwarePage } from './pages/HardwarePage'
import { IntelligenceCouncilPage } from './pages/IntelligenceCouncilPage'
import { LiveOperationsPage } from './pages/LiveOperationsPage'
import { ModelArenaPage } from './pages/ModelArenaPage'
import { ResearchLabPage } from './pages/ResearchLabPage'
import { ProposalsPage } from './pages/ProposalsPage'
import { SecurityApprovalsPage } from './pages/SecurityApprovalsPage'
import { SettingsPage } from './pages/SettingsPage'
import { SkillFactoryPage } from './pages/SkillFactoryPage'
import { TrainingLabPage } from './pages/TrainingLabPage'
import type {
  Connection,
  DashboardData,
  Hardware,
  NexusSettings,
  OverviewSnapshot,
  PageId,
  TelemetrySample,
} from './types'

export function App() {
  const [page, setPage] = useState<PageId>('command')
  const [tabs, setTabs] = useState<PageId[]>(['command'])
  const [collapsed, setCollapsed] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [filter, setFilter] = useState('')

  const [connection, setConnection] = useState<Connection | null>(null)
  const [dashboard, setDashboard] = useState<DashboardData | null>(null)
  const [overview, setOverview] = useState<OverviewSnapshot | null>(null)
  const [settings, setSettings] = useState<NexusSettings | null>(null)
  const [hardware, setHardware] = useState<Hardware | null>(null)
  const [samples, setSamples] = useState<TelemetrySample[]>([])
  const [live, setLive] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [emergencyBusy, setEmergencyBusy] = useState(false)

  const mainRef = useRef<HTMLElement>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)

  const currentPage = ALL_PAGES.find(item => item.id === page) ?? ALL_PAGES[0]
  const filteredPages = ALL_PAGES.filter(item => {
    const q = filter.trim().toLowerCase()
    return !q || item.label.toLowerCase().includes(q) || item.subtitle.toLowerCase().includes(q)
  })

  const navigate = useCallback((id: PageId) => {
    setPage(id)
    setTabs(prev => (prev.includes(id) ? prev : [...prev, id]))
    setPaletteOpen(false)
    setFilter('')
    mainRef.current?.scrollTo({ top: 0 })
  }, [])

  const closeTab = (id: PageId) => {
    if (tabs.length <= 1) return
    const idx = tabs.indexOf(id)
    const remaining = tabs.filter(t => t !== id)
    setTabs(remaining)
    if (page === id) {
      navigate(remaining[Math.max(0, idx - 1)])
    }
  }

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPaletteOpen(prev => !prev)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (paletteOpen && !dialog.open) dialog.showModal()
    if (!paletteOpen && dialog.open) dialog.close()
  }, [paletteOpen])

  useEffect(() => {
    let active = true
    setError('')
    openConnection()
      .then(conn => {
        if (active) setConnection(conn)
      })
      .catch(err => {
        if (active) setError(getError(err))
      })
    return () => {
      active = false
    }
  }, [attempt])

  const refreshShell = useCallback(async () => {
    if (!connection) return
    try {
      const [dash, ov] = await Promise.all([
        api<DashboardData>(connection, '/dashboard'),
        api<OverviewSnapshot>(connection, '/nexus/overview').catch(() => null),
      ])
      setDashboard(dash)
      if (dash.settings) setSettings(dash.settings)
      if (dash.hardware) {
        setHardware(prev => (prev && prev.timestamp > dash.hardware.timestamp ? prev : dash.hardware))
      }
      if (ov) setOverview(ov)
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    if (!connection) return
    void refreshShell()
    const disconnectWs = connectTelemetry(
      connection,
      hw => {
        setHardware(hw)
        setSamples(prev => appendTelemetrySample(prev, hw))
      },
      setLive,
    )
    const poll = setInterval(() => {
      void refreshShell()
    }, 5000)
    return () => {
      disconnectWs()
      clearInterval(poll)
    }
  }, [connection, refreshShell])

  const operatingMode =
    overview?.operating_state?.mode ??
    dashboard?.operating_state?.mode ??
    overview?.mode ??
    'SUPERVISED'
  const emergencyStopped = Boolean(
    overview?.operating_state?.emergency_stop ??
      dashboard?.operating_state?.emergency_stop ??
      overview?.emergency_stop ??
      overview?.governor?.emergency_stop,
  )
  const corpConnected = Boolean(overview?.bridge?.corp_db_exists || overview?.bridge?.db_exists || overview?.bridge?.repo_exists)
  const ollamaOnline = Boolean(dashboard?.ollama?.online ?? overview?.ollama?.online)
  const gpu = hardware?.gpus?.[0]
  const vramLabel =
    gpu?.total_bytes && gpu.used_bytes != null
      ? `${formatBytes(gpu.used_bytes)}/${formatBytes(gpu.total_bytes)}`
      : gpu
        ? gpu.name
        : 'CPU Only'

  async function toggleEmergencyStop() {
    if (!connection) return
    setEmergencyBusy(true)
    try {
      await api(
        connection,
        '/nexus/operations/emergency-stop',
        json('POST', {
          active: !emergencyStopped,
          reason: !emergencyStopped ? 'Founder triggered global Emergency Stop from Nexus header' : 'Founder cleared Emergency Stop',
        }),
      )
      await refreshShell()
    } catch (err) {
      setError(getError(err))
    } finally {
      setEmergencyBusy(false)
    }
  }

  function renderPage(id: PageId) {
    if (!connection) {
      return (
        <div className="nx-card nx-empty">
          <strong>Connecting to local LARP AI Nexus backend…</strong>
          <p className="nx-muted">Establishing loopback HTTP & WebSocket telemetry session.</p>
        </div>
      )
    }
    switch (id) {
      case 'command':
        return (
          <CommandCentrePage
            connection={connection}
            dashboard={dashboard}
            hardware={hardware}
            overview={overview}
            onNavigate={navigate}
            onRefreshShell={refreshShell}
          />
        )
      case 'council':
        return <IntelligenceCouncilPage connection={connection} />
      case 'bridge':
        return <CorporationBridgePage connection={connection} />
      case 'research':
        return <ResearchLabPage connection={connection} />
      case 'arena':
        return <ModelArenaPage connection={connection} dashboard={dashboard} />
      case 'failures':
        return <FailureIntelligencePage connection={connection} />
      case 'skills':
        return <SkillFactoryPage connection={connection} />
      case 'brain':
        return <BrainPage connection={connection} />
      case 'training':
        return <TrainingLabPage connection={connection} />
      case 'proposals':
        return <ProposalsPage connection={connection} />
      case 'operations':
        return <LiveOperationsPage connection={connection} onRefreshShell={refreshShell} />
      case 'security':
        return <SecurityApprovalsPage connection={connection} onRefreshShell={refreshShell} />
      case 'hardware':
        return <HardwarePage connection={connection} hardware={hardware} samples={samples} live={live} />
      case 'settings':
        return (
          <SettingsPage
            connection={connection}
            settings={settings}
            onSettingsUpdated={next => setSettings(next)}
          />
        )
    }
  }

  return (
    <div className={`nx-shell ${collapsed ? 'collapsed' : ''}`}>
      <aside className="nx-sidebar" aria-label="Nexus Navigation">
        <div className="nx-brand">
          <button type="button" className="nx-brand-btn" onClick={() => navigate('command')}>
            <span className="nx-brand-mark" aria-hidden="true">
              <span />
              <span />
            </span>
            <span className="nx-brand-copy">
              <strong>
                LARP AI <span>NEXUS</span>
              </strong>
              <small>Research &amp; Intelligence Lab</small>
            </span>
          </button>
          <button
            type="button"
            className="nx-icon-btn"
            aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            title={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            onClick={() => setCollapsed(prev => !prev)}
          >
            {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        </div>

        <nav className="nx-nav">
          {NAV_SECTIONS.map(section => (
            <div key={section.label} className="nx-nav-section">
              <h2>{section.label}</h2>
              {section.entries.map(entry => {
                const Icon = entry.icon
                const selected = page === entry.id
                return (
                  <button
                    key={entry.id}
                    type="button"
                    className={`nx-nav-item ${selected ? 'selected' : ''}`}
                    title={entry.label}
                    aria-label={entry.label}
                    aria-current={selected ? 'page' : undefined}
                    onClick={() => navigate(entry.id)}
                  >
                    <Icon size={16} strokeWidth={1.75} />
                    <span>{entry.label}</span>
                  </button>
                )
              })}
            </div>
          ))}
        </nav>

        <div className="nx-sidebar-footer">
          <span className="nx-local-badge">
            <ShieldCheck size={15} />
          </span>
          <span>
            <strong>Isolated Nexus Lab</strong>
            <small>{dashboard ? `v${dashboard.version}` : 'v1.0.0'} · Read-Only Corp</small>
          </span>
        </div>
      </aside>

      <header className="nx-topbar">
        <div className="nx-breadcrumbs">
          <span>{currentPage.section}</span>
          <ChevronRight size={13} />
          <strong>{currentPage.label}</strong>
        </div>

        <div className="nx-topbar-right">
          <div className="nx-header-telemetry" role="status" aria-label="System telemetry summary">
            <StatusPill label={`MODE: ${operatingMode}`} tone="purple" />
            <StatusPill
              label={corpConnected ? 'CORP: CONNECTED' : 'CORP: OFFLINE'}
              tone={corpConnected ? 'emerald' : 'muted'}
            />
            <StatusPill
              label={ollamaOnline ? 'OLLAMA: ONLINE' : 'OLLAMA: OFFLINE'}
              tone={ollamaOnline ? 'cyan' : 'amber'}
            />
            <span className="nx-hw-chip nx-mono">
              RAM {formatPct(hardware?.ram?.percent)} · {vramLabel}
            </span>
          </div>

          <button type="button" className="nx-search-trigger" onClick={() => setPaletteOpen(true)}>
            <Search size={14} />
            <span>Jump</span>
            <kbd>Ctrl K</kbd>
          </button>

          <button
            type="button"
            className={`nx-btn nx-emergency-btn ${emergencyStopped ? 'engaged' : ''}`}
            disabled={!connection || emergencyBusy}
            onClick={() => void toggleEmergencyStop()}
          >
            <AlertOctagon size={14} />
            <span>{emergencyStopped ? 'Resume (Stop Active)' : 'Emergency Stop'}</span>
          </button>
        </div>
      </header>

      <main id="workspace" ref={mainRef} className="nx-main">
        <div className="nx-content">
          {emergencyStopped && (
            <div className="nx-notice nx-notice-rose" role="alert">
              <strong>EMERGENCY STOP ENGAGED:</strong> All autonomous missions, research runs, and Ollama GPU dispatches are halted until cleared.
            </div>
          )}

          {error && (
            <div className="nx-notice nx-notice-rose" role="alert">
              <span>{error}</span>
              <button
                type="button"
                className="nx-btn nx-btn-xs"
                onClick={() => {
                  setConnection(null)
                  setAttempt(v => v + 1)
                }}
              >
                Reconnect
              </button>
            </div>
          )}

          {tabs.length > 1 && (
            <div className="nx-tabs" role="tablist" aria-label="Open views">
              {tabs.map(id => {
                const entry = ALL_PAGES.find(p => p.id === id)
                if (!entry) return null
                return (
                  <div key={id} className={`nx-tab ${page === id ? 'active' : ''}`}>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={page === id}
                      onClick={() => navigate(id)}
                    >
                      {entry.label}
                    </button>
                    <button
                      type="button"
                      className="nx-tab-close"
                      aria-label={`Close ${entry.label}`}
                      onClick={() => closeTab(id)}
                    >
                      <X size={12} />
                    </button>
                  </div>
                )
              })}
            </div>
          )}

          {renderPage(page)}
        </div>
      </main>

      <dialog
        ref={dialogRef}
        className="nx-palette"
        aria-label="Quick view switcher"
        onClose={() => setPaletteOpen(false)}
      >
        <div className="nx-palette-head">
          <Search size={15} />
          <input
            type="search"
            autoFocus
            value={filter}
            onChange={e => setFilter(e.target.value)}
            placeholder="Jump to any of the 14 Nexus views..."
          />
          <button type="button" className="nx-icon-btn" onClick={() => setPaletteOpen(false)} aria-label="Close quick jump">
            <X size={14} />
          </button>
        </div>
        <div className="nx-palette-list">
          {filteredPages.map(entry => {
            const Icon = entry.icon
            return (
              <button key={entry.id} type="button" onClick={() => navigate(entry.id)}>
                <Icon size={15} />
                <div>
                  <strong>{entry.label}</strong>
                  <small>{entry.subtitle}</small>
                </div>
              </button>
            )
          })}
        </div>
        <div className="nx-palette-foot">
          <Command size={12} />
          <span>14 Nexus Modules · Esc to close</span>
        </div>
      </dialog>
    </div>
  )
}
export default App
