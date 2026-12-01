import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Activity,
  AlertOctagon,
  ArrowRight,
  Bot,
  Cpu,
  FlaskConical,
  Link2,
  Play,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react'
import { api, asArray, formatBytes, formatPct, formatTime, json, getError } from '../api'
import { EmptyState, MetricCard, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import { OPERATING_MODES } from '../types'
import type {
  BridgeDiscovery,
  Connection,
  DashboardData,
  Hardware,
  MissionSummary,
  NexusAgent,
  OperatingMode,
  OverviewSnapshot,
  PageId,
} from '../types'

export function CommandCentrePage({
  connection,
  dashboard,
  hardware,
  overview,
  onNavigate,
  onRefreshShell,
}: {
  connection: Connection
  dashboard: DashboardData | null
  hardware: Hardware | null
  overview: OverviewSnapshot | null
  onNavigate: (page: PageId) => void
  onRefreshShell: () => Promise<void>
}) {
  const [agents, setAgents] = useState<NexusAgent[]>([])
  const [missions, setMissions] = useState<MissionSummary[]>([])
  const [objective, setObjective] = useState('')
  const [title, setTitle] = useState('')
  const [mode, setMode] = useState<OperatingMode>(overview?.operating_state?.mode ?? overview?.mode ?? 'SUPERVISED')
  const [tokenBudget, setTokenBudget] = useState(60000)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [agentResp, missionResp] = await Promise.all([
        api<unknown>(connection, '/nexus/agents'),
        api<unknown>(connection, '/nexus/missions'),
      ])
      setAgents(asArray<NexusAgent>(agentResp, 'agents', 'items'))
      setMissions(asArray<MissionSummary>(missionResp, 'missions', 'items'))
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    const serverMode = overview?.operating_state?.mode ?? overview?.mode
    if (serverMode) setMode(serverMode)
  }, [overview?.mode, overview?.operating_state?.mode])

  const effectiveAgents = agents.length ? agents : asArray<NexusAgent>(overview?.agents, 'agents')
  const effectiveMissions = missions.length ? missions : asArray<MissionSummary>(overview?.missions, 'missions')
  const bridge: BridgeDiscovery | undefined = overview?.bridge
  const gpu = hardware?.gpus?.[0]
  const vramPct =
    gpu?.total_bytes && gpu.used_bytes != null && gpu.total_bytes > 0
      ? Math.round((gpu.used_bytes / gpu.total_bytes) * 100)
      : null
  const residentModels =
    overview?.resident_models?.length
      ? overview.resident_models
      : overview?.governor?.resident_models?.length
        ? overview.governor.resident_models
        : dashboard?.ollama?.active?.map(item => item.name) ?? []

  const activeMissionsCount =
    overview?.active_missions ??
    effectiveMissions.filter(m => ['QUEUED', 'RUNNING', 'WAITING_COMPUTE', 'AWAITING_APPROVAL', 'PAUSED'].includes(m.status.toUpperCase())).length
  const totalTasksCompleted = effectiveAgents.reduce((acc, item) => acc + (item.tasks_completed ?? 0), 0)
  const totalTasksFailed = effectiveAgents.reduce((acc, item) => acc + (item.tasks_failed ?? 0), 0)
  const totalTokensUsed = effectiveMissions.reduce((acc, item) => acc + (item.tokens_used ?? 0), 0)

  async function launchMission(event: FormEvent) {
    event.preventDefault()
    const cleanObjective = objective.trim()
    if (cleanObjective.length < 5) {
      setError('Founder Objective must be at least 5 characters.')
      return
    }
    const cleanTitle = (title.trim() || cleanObjective.slice(0, 72)).padEnd(2, '_')
    setBusy(true)
    setNotice('')
    setError('')
    try {
      const created = await api<MissionSummary>(
        connection,
        '/nexus/missions',
        json('POST', {
          title: cleanTitle,
          objective: cleanObjective,
          mode,
          token_budget: Math.max(4096, Math.min(500000, Number(tokenBudget) || 60000)),
          run_async: true,
        }),
      )
      setObjective('')
      setTitle('')
      setNotice(`Mission "${created.title || created.id}" queued in ${mode} mode.`)
      await Promise.all([load(), onRefreshShell()])
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Command Centre"
        subtitle="Independent autonomous multi-agent intelligence, evaluation, and Corporation research observatory."
        badge={<StatusPill label={overview?.operating_state?.mode ?? overview?.mode ?? mode} />}
        actions={
          <button type="button" className="nx-btn" onClick={() => void Promise.all([load(), onRefreshShell()])}>
            <RefreshCw size={14} /> Refresh
          </button>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <section className="nx-hero">
        <div className="nx-hero-grid">
          <form className="nx-launch-form" onSubmit={launchMission}>
            <div className="nx-eyebrow">
              <span className="nx-eyebrow-dot" /> FOUNDER OBJECTIVE DISPATCH
            </div>
            <h2>Launch Nexus Intelligence Mission</h2>
            <p className="nx-muted">
              Task ATHENA to coordinate PROMETHEUS, HEPHAESTUS, ARGUS, and MNEMOS over a dependency-checked DAG with single-slot GPU governance.
            </p>
            <div className="nx-form-row">
              <label className="nx-field">
                <span>Mission Title (optional)</span>
                <input
                  type="text"
                  maxLength={140}
                  value={title}
                  onChange={e => setTitle(e.target.value)}
                  placeholder="e.g., Audit Corporation failure patterns & benchmark local models"
                />
              </label>
              <label className="nx-field">
                <span>Operating Mode</span>
                <select value={mode} onChange={e => setMode(e.target.value as OperatingMode)}>
                  {OPERATING_MODES.map(m => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </label>
              <label className="nx-field">
                <span>Token Budget</span>
                <input
                  type="number"
                  min={4096}
                  max={500000}
                  step={1000}
                  value={tokenBudget}
                  onChange={e => setTokenBudget(Number(e.target.value) || 60000)}
                />
              </label>
            </div>
            <label className="nx-field">
              <span>Founder Objective</span>
              <textarea
                rows={3}
                required
                value={objective}
                onChange={e => setObjective(e.target.value)}
                placeholder="Describe the research objective, benchmark audit, failure investigation, or isolated improvement proposal..."
              />
            </label>
            <div className="nx-action-row">
              <button type="submit" className="nx-btn nx-btn-primary" disabled={busy || !objective.trim()}>
                <Play size={14} /> {busy ? 'Dispatching…' : 'Launch Mission'}
              </button>
              <button type="button" className="nx-btn" onClick={() => onNavigate('council')}>
                Open Intelligence Council <ArrowRight size={14} />
              </button>
              <button type="button" className="nx-btn" onClick={() => onNavigate('bridge')}>
                Corporation Bridge <ArrowRight size={14} />
              </button>
            </div>
          </form>

          <div className="nx-hero-side">
            <div className="nx-stat-box">
              <div className="nx-stat-box-head">
                <Link2 size={15} />
                <strong>Corporation Bridge (Read-Only)</strong>
                <StatusPill label={bridge?.corp_db_exists || bridge?.db_exists ? 'CONNECTED' : bridge?.repo_exists ? 'DISCOVERED' : 'CHECKING'} />
              </div>
              <dl className="nx-kv">
                <div><dt>Installed / Repo Version</dt><dd>{bridge?.installed_version || bridge?.readme_version || 'Not installed / N/A'}</dd></div>
                <div><dt>Corp DB Schema</dt><dd>{bridge?.corp_db_user_version != null ? `v${bridge.corp_db_user_version}` : '—'}</dd></div>
                <div><dt>Corp Projects / Evals</dt><dd>{bridge ? `${bridge.counts?.projects ?? bridge.project_count ?? 0} / ${bridge.counts?.model_eval_runs ?? bridge.eval_count ?? 0}` : '—'}</dd></div>
                <div><dt>Repo HEAD</dt><dd className="nx-mono">{bridge?.git_head ? String(bridge.git_head).slice(0, 10) : '—'}</dd></div>
              </dl>
            </div>

            <div className="nx-stat-box">
              <div className="nx-stat-box-head">
                <Cpu size={15} />
                <strong>Compute & Resident Model</strong>
                <StatusPill label={dashboard?.ollama?.online ? 'OLLAMA ONLINE' : 'OLLAMA OFFLINE'} />
              </div>
              <dl className="nx-kv">
                <div><dt>Resident Model(s)</dt><dd className="nx-mono">{residentModels.length ? residentModels.join(', ') : 'None loaded'}</dd></div>
                <div><dt>RAM Utilization</dt><dd>{hardware ? `${formatPct(hardware.ram.percent)} (${formatBytes(hardware.ram.used_bytes)} / ${formatBytes(hardware.ram.total_bytes)})` : '—'}</dd></div>
                <div><dt>GPU / VRAM</dt><dd>{gpu ? `${gpu.name} · ${vramPct != null ? `${vramPct}%` : '—'} (${formatBytes(gpu.used_bytes)} / ${formatBytes(gpu.total_bytes)})` : 'No NVIDIA GPU detected'}</dd></div>
                <div><dt>External Corp Active</dt><dd>{hardware?.processes?.larp_backend_active ? 'Yes (Yielding)' : 'No'}</dd></div>
              </dl>
            </div>
          </div>
        </div>
      </section>

      <div className="nx-metrics-4">
        <MetricCard
          label="Active Missions"
          value={activeMissionsCount}
          hint={`${effectiveMissions.length} total recorded missions`}
          icon={Activity}
          accent="cyan"
        />
        <MetricCard
          label="Pending Approvals"
          value={overview?.pending_approvals ?? 0}
          hint="Founder cryptographic sign-off queue"
          icon={ShieldCheck}
          accent="amber"
        />
        <MetricCard
          label="Verified Experiments"
          value={overview?.verified_experiments ?? 0}
          hint={`${overview?.investigations_count ?? 0} failure investigations`}
          icon={FlaskConical}
          accent="purple"
        />
        <MetricCard
          label="Execution Counters"
          value={`${totalTasksCompleted} / ${totalTasksFailed}`}
          hint={`Completed / Failed · ${totalTokensUsed.toLocaleString()} tokens used`}
          icon={AlertOctagon}
          accent="indigo"
        />
      </div>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Persistent Intelligence Council (5 Agents)</h2>
            <p>Live operational states, current mission nodes, and assigned local models</p>
          </div>
          <button type="button" className="nx-btn nx-btn-ghost" onClick={() => onNavigate('council')}>
            Inspect Council & DAG <ArrowRight size={14} />
          </button>
        </div>
        {effectiveAgents.length ? (
          <div className="nx-agent-strip">
            {effectiveAgents.map(agent => (
              <article key={agent.id} className="nx-agent-mini">
                <div className="nx-agent-mini-top">
                  <span className="nx-agent-callsign">
                    <Bot size={14} /> {agent.callsign}
                  </span>
                  <StatusPill label={agent.operational_state} />
                </div>
                <strong>{agent.title}</strong>
                <small className="nx-mono">{agent.assigned_model_id || 'Unassigned (Dynamic Routing)'}</small>
                <div className="nx-agent-mini-stats">
                  <span>Done: {agent.tasks_completed ?? 0}</span>
                  <span>Failed: {agent.tasks_failed ?? 0}</span>
                  <span>Node: {agent.current_node_id ? agent.current_node_id.slice(0, 8) : '—'}</span>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <EmptyState
            icon={Bot}
            title="Waiting for Council Registry"
            description="Persistent Nexus agents will populate once the backend connection initializes."
          />
        )}
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Recent Missions & Investigations</h2>
            <p>Real mission execution ledger — zero fabricated progress</p>
          </div>
          <button type="button" className="nx-btn nx-btn-ghost" onClick={() => onNavigate('operations')}>
            Live Operations <ArrowRight size={14} />
          </button>
        </div>
        {effectiveMissions.length ? (
          <div className="nx-table-wrap">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Mode</th>
                  <th>Status</th>
                  <th>Tokens Used</th>
                  <th>Updated</th>
                </tr>
              </thead>
              <tbody>
                {effectiveMissions.slice(0, 10).map(mission => (
                  <tr key={mission.id}>
                    <td>
                      <strong>{mission.title}</strong>
                      <small>{mission.objective}</small>
                    </td>
                    <td><StatusPill label={mission.mode} /></td>
                    <td><StatusPill label={mission.status} /></td>
                    <td className="nx-mono">{mission.tokens_used.toLocaleString()} / {mission.token_budget.toLocaleString()}</td>
                    <td className="nx-mono">{formatTime(mission.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            icon={Activity}
            title="No missions launched yet"
            description="Enter a Founder Objective above and click Launch Mission to execute a live multi-agent research DAG."
          />
        )}
      </section>
    </div>
  )
}
