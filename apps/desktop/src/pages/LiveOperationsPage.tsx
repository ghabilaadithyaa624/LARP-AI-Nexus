import { useCallback, useEffect, useState } from 'react'
import { Activity, Pause, Play, Radio, RefreshCw, Square } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import { OPERATING_MODES } from '../types'
import type {
  Connection,
  MissionCheckpoint,
  MissionSummary,
  MonitorTick,
  NexusEvent,
  OperatingMode,
  OperationsSnapshot,
} from '../types'

export function LiveOperationsPage({
  connection,
  onRefreshShell,
}: {
  connection: Connection
  onRefreshShell: () => Promise<void>
}) {
  const [ops, setOps] = useState<OperationsSnapshot | null>(null)
  const [missions, setMissions] = useState<MissionSummary[]>([])
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [opRes, mRes] = await Promise.all([
        api<OperationsSnapshot>(connection, '/nexus/operations'),
        api<unknown>(connection, '/nexus/missions'),
      ])
      setOps(opRes)
      setMissions(asArray<MissionSummary>(mRes, 'missions', 'items'))
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  const state = ops?.operating_state ?? ops?.state
  const ticks = asArray<MonitorTick>(ops?.monitor_ticks ?? ops?.ticks, 'items')
  const events = asArray<NexusEvent>(ops?.events, 'items')
  const checkpoints = asArray<MissionCheckpoint>(ops?.checkpoints, 'items')

  async function switchMode(mode: OperatingMode) {
    setBusy(`mode:${mode}`)
    setNotice('')
    setError('')
    try {
      await api(connection, '/nexus/operations/mode', json('POST', { mode }))
      setNotice(`Operating mode switched to ${mode}.`)
      await Promise.all([load(), onRefreshShell()])
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  async function runMonitorTick() {
    setBusy('tick')
    setNotice('')
    setError('')
    try {
      await api(connection, '/nexus/operations/monitor-tick', json('POST', {}))
      setNotice('Monitor daemon tick executed cleanly.')
      await Promise.all([load(), onRefreshShell()])
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  async function controlMission(id: string, action: 'pause' | 'resume' | 'cancel') {
    setBusy(`${id}:${action}`)
    setNotice('')
    setError('')
    try {
      await api(connection, `/nexus/missions/${encodeURIComponent(id)}/${action}`, json('POST', {}))
      setNotice(`Mission ${id} ${action} requested.`)
      await Promise.all([load(), onRefreshShell()])
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Live Operations"
        subtitle="Operating mode control, autonomous monitor daemon ticks, task graph event stream, and mission checkpoints."
        badge={state ? <StatusPill label={state.mode} /> : undefined}
        actions={
          <div className="nx-action-row">
            <button type="button" className="nx-btn" onClick={() => void load()}>
              <RefreshCw size={14} /> Refresh
            </button>
            <button
              type="button"
              className="nx-btn nx-btn-primary"
              disabled={busy === 'tick'}
              onClick={() => void runMonitorTick()}
            >
              <Radio size={14} /> {busy === 'tick' ? 'Running Tick…' : 'Monitor Tick'}
            </button>
          </div>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Operating Mode Switcher</h2>
            <p>
              Interval: {state?.monitor_interval_sec ?? 30}s · Default Token Budget:{' '}
              {(state?.default_token_budget ?? 60000).toLocaleString()} · Emergency Stop:{' '}
              {state?.emergency_stop ? 'ENGAGED' : 'Clear'}
            </p>
          </div>
        </div>
        <div className="nx-mode-bar">
          {OPERATING_MODES.map(m => (
            <button
              key={m}
              type="button"
              className={`nx-mode-btn ${state?.mode === m ? 'selected' : ''}`}
              disabled={Boolean(busy)}
              onClick={() => void switchMode(m)}
            >
              <strong>{m}</strong>
              <small>
                {m === 'MANUAL' && 'Founder triggers every task explicitly'}
                {m === 'SUPERVISED' && 'Council executes DAG; Founder approves critical changes'}
                {m === 'RESEARCH' && 'Prioritizes PROMETHEUS & Model Arena benchmarks'}
                {m === 'MONITOR' && 'Passive read-only Corp & hardware watch'}
                {m === 'IMPROVEMENT' && 'Isolated worktree proposal drafting & verification'}
              </small>
            </button>
          ))}
        </div>
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Active & Recorded Missions ({missions.length})</h2>
            <p>Pause, resume, or cancel mission execution gracefully at checkpoint boundaries</p>
          </div>
          <Activity size={16} />
        </div>
        {missions.length ? (
          <div className="nx-table-wrap">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>Mission</th>
                  <th>Mode</th>
                  <th>Status</th>
                  <th>Tokens</th>
                  <th>Controls</th>
                </tr>
              </thead>
              <tbody>
                {missions.map(m => (
                  <tr key={m.id}>
                    <td>
                      <strong>{m.title}</strong>
                      <small>{m.summary || m.objective}</small>
                    </td>
                    <td><StatusPill label={m.mode} /></td>
                    <td><StatusPill label={m.status} /></td>
                    <td className="nx-mono">{m.tokens_used.toLocaleString()} / {m.token_budget.toLocaleString()}</td>
                    <td>
                      <div className="nx-action-row">
                        <button
                          type="button"
                          className="nx-btn nx-btn-xs"
                          disabled={Boolean(busy)}
                          onClick={() => void controlMission(m.id, 'pause')}
                        >
                          <Pause size={12} /> Pause
                        </button>
                        <button
                          type="button"
                          className="nx-btn nx-btn-xs"
                          disabled={Boolean(busy)}
                          onClick={() => void controlMission(m.id, 'resume')}
                        >
                          <Play size={12} /> Resume
                        </button>
                        <button
                          type="button"
                          className="nx-btn nx-btn-xs nx-btn-danger"
                          disabled={Boolean(busy)}
                          onClick={() => void controlMission(m.id, 'cancel')}
                        >
                          <Square size={12} /> Cancel
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            icon={Activity}
            title="No active missions"
            description="Launch a mission from Command Centre to track and control live execution here."
          />
        )}
      </section>

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Task Graph Live Events ({events.length})</h2>
              <p>Persisted DAG transition, governor, and review stream</p>
            </div>
          </div>
          {events.length ? (
            <div className="nx-stream">
              {events.slice(0, 40).map(ev => (
                <article key={ev.id} className="nx-stream-item">
                  <div className="nx-stream-meta">
                    <StatusPill label={ev.event_type} />
                    <strong className="nx-mono">{ev.actor}</strong>
                    <time>{formatTime(ev.created_at)}</time>
                  </div>
                  <p>{ev.summary}</p>
                </article>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={Radio}
              title="No live events yet"
              description="Run a Monitor Tick or launch a mission to observe live DAG events."
            />
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Checkpoint Recovery & Monitor Ticks</h2>
              <p>SQLite WAL mission recovery checkpoints & recent daemon ticks</p>
            </div>
          </div>
          {checkpoints.length || ticks.length ? (
            <div className="nx-stack">
              {checkpoints.slice(0, 10).map(cp => (
                <div key={cp.id} className="nx-subcard nx-compact">
                  <div className="nx-section-head">
                    <span className="nx-mono">Mission {cp.mission_id.slice(0, 8)} · seq #{cp.seq}</span>
                    <StatusPill label={cp.status} />
                  </div>
                  <small className="nx-mono nx-faint">{formatTime(cp.created_at)}</small>
                </div>
              ))}
              {ticks.slice(0, 8).map(tick => {
                const actions = parseJsonField<string[]>(tick.actions_taken, tick.actions_taken_json, [])
                return (
                  <div key={tick.id} className="nx-subcard nx-compact">
                    <div className="nx-section-head">
                      <span className="nx-mono">Tick #{tick.id} ({tick.mode})</span>
                      <StatusPill label={tick.ollama_online ? 'OLLAMA ON' : 'OLLAMA OFF'} />
                    </div>
                    <p className="nx-muted">{tick.summary || `Corp: ${tick.corp_status} · Findings: ${tick.findings_count}`}</p>
                    {actions.length > 0 && <small className="nx-mono nx-faint">Actions: {actions.join(', ')}</small>}
                  </div>
                )
              })}
            </div>
          ) : (
            <EmptyState
              icon={Activity}
              title="No checkpoints or monitor ticks"
              description="Execute a Monitor Tick or run a mission to record recovery checkpoints."
            />
          )}
        </section>
      </div>
    </div>
  )
}
