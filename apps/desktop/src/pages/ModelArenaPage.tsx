import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Cpu, Play, PowerOff, RefreshCw, Search, ShieldAlert, Swords } from 'lucide-react'
import { api, asArray, formatBytes, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type {
  ArenaRun,
  ArenaSuite,
  Connection,
  CorpRoutingRecommendation,
  DashboardData,
  ModelRegistryEntry,
  RoutingPolicy,
} from '../types'

export function ModelArenaPage({
  connection,
  dashboard,
}: {
  connection: Connection
  dashboard: DashboardData | null
}) {
  const [models, setModels] = useState<ModelRegistryEntry[]>([])
  const [suites, setSuites] = useState<ArenaSuite[]>([])
  const [runs, setRuns] = useState<ArenaRun[]>([])
  const [recommendations, setRecommendations] = useState<CorpRoutingRecommendation[]>([])
  const [policies, setPolicies] = useState<RoutingPolicy[]>([])
  const [selectedSuite, setSelectedSuite] = useState('')
  const [selectedModels, setSelectedModels] = useState<string[]>([])
  const [useLiveOllama, setUseLiveOllama] = useState(true)
  const [unloadTarget, setUnloadTarget] = useState('')
  const [busyAction, setBusyAction] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [mRes, sRes, rRes, recRes, polRes] = await Promise.all([
        api<unknown>(connection, '/nexus/models'),
        api<unknown>(connection, '/nexus/arena/suites'),
        api<unknown>(connection, '/nexus/arena/runs'),
        api<unknown>(connection, '/nexus/arena/recommendations'),
        api<unknown>(connection, '/nexus/router/policies'),
      ])
      const mList = asArray<ModelRegistryEntry>(mRes, 'models', 'items')
      const sList = asArray<ArenaSuite>(sRes, 'suites', 'items')
      setModels(mList)
      setSuites(sList)
      setRuns(asArray<ArenaRun>(rRes, 'runs', 'items'))
      setRecommendations(asArray<CorpRoutingRecommendation>(recRes, 'recommendations', 'items'))
      setPolicies(asArray<RoutingPolicy>(polRes, 'policies', 'items'))
      setSelectedSuite(prev => prev || sList[0]?.id || '')
      setSelectedModels(prev => (prev.length ? prev : mList.filter(m => !m.is_embedding).slice(0, 2).map(m => m.model_name)))
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  async function discoverModels() {
    setBusyAction('discover')
    setNotice('')
    setError('')
    try {
      const res = await api<unknown>(connection, '/nexus/models/discover', json('POST', {}))
      const found = asArray<ModelRegistryEntry>(res, 'models', 'items')
      setNotice(`Model discovery finished (${found.length || models.length} cataloged).`)
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusyAction('')
    }
  }

  async function unloadModel() {
    setBusyAction('unload')
    setNotice('')
    setError('')
    try {
      const target = unloadTarget.trim() || dashboard?.ollama?.active?.[0]?.name || ''
      await api(
        connection,
        '/nexus/models/unload',
        json('POST', target ? { model_name: target } : {}),
      )
      setNotice(target ? `Requested unload for ${target}.` : 'Requested unload for resident Ollama models.')
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusyAction('')
    }
  }

  async function runBenchmark(event: FormEvent) {
    event.preventDefault()
    if (!selectedSuite) return
    setBusyAction('benchmark')
    setNotice('')
    setError('')
    try {
      await api(
        connection,
        '/nexus/arena/run',
        json('POST', {
          suite_id: selectedSuite,
          model_names: selectedModels.length ? selectedModels : undefined,
          use_live_ollama: useLiveOllama,
        }),
      )
      setNotice(`Benchmark run completed on suite ${selectedSuite}.`)
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusyAction('')
    }
  }

  function toggleModel(modelName: string) {
    setSelectedModels(prev =>
      prev.includes(modelName) ? prev.filter(m => m !== modelName) : [...prev, modelName],
    )
  }

  const residentNames = dashboard?.ollama?.active?.map(m => m.name) ?? []

  return (
    <div className="nx-page">
      <PageHeader
        title="Model Arena"
        subtitle="Discover local Ollama models, run frozen zero-contamination evaluation suites, and compare larp-engineer:v1 vs general models."
        actions={
          <div className="nx-action-row">
            <button type="button" className="nx-btn" onClick={() => void load()}>
              <RefreshCw size={14} /> Refresh
            </button>
            <button
              type="button"
              className="nx-btn nx-btn-primary"
              disabled={busyAction === 'discover'}
              onClick={() => void discoverModels()}
            >
              <Search size={14} /> {busyAction === 'discover' ? 'Discovering…' : 'Discover Local Models'}
            </button>
            <button
              type="button"
              className="nx-btn nx-btn-danger"
              disabled={busyAction === 'unload'}
              onClick={() => void unloadModel()}
            >
              <PowerOff size={14} /> {busyAction === 'unload' ? 'Unloading…' : 'Unload Model'}
            </button>
          </div>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Run Frozen Benchmark Suite</h2>
              <p>Sequential GPU placement via SharedComputeGovernor — single heavyweight model in VRAM</p>
            </div>
            <Swords size={16} />
          </div>
          <form className="nx-form-grid" onSubmit={runBenchmark}>
            <label className="nx-field">
              <span>Frozen Evaluation Suite</span>
              <select value={selectedSuite} onChange={e => setSelectedSuite(e.target.value)}>
                {suites.length ? (
                  suites.map(suite => (
                    <option key={suite.id} value={suite.id}>
                      {suite.title} (v{suite.version})
                    </option>
                  ))
                ) : (
                  <option value="">No suites loaded</option>
                )}
              </select>
            </label>
            <div className="nx-field">
              <span>Select Models to Benchmark</span>
              {models.length ? (
                <div className="nx-check-grid">
                  {models.map(m => (
                    <label key={m.id} className="nx-check-inline">
                      <input
                        type="checkbox"
                        checked={selectedModels.includes(m.model_name)}
                        onChange={() => toggleModel(m.model_name)}
                      />
                      <span className="nx-mono">{m.model_name}</span>
                    </label>
                  ))}
                </div>
              ) : (
                <p className="nx-faint">Click Discover Local Models first.</p>
              )}
            </div>
            <div className="nx-form-row">
              <label className="nx-check-inline">
                <input
                  type="checkbox"
                  checked={useLiveOllama}
                  onChange={e => setUseLiveOllama(e.target.checked)}
                />
                <span>Use live Ollama inference</span>
              </label>
              <label className="nx-field">
                <span>Specific Model to Unload (optional)</span>
                <input
                  type="text"
                  value={unloadTarget}
                  onChange={e => setUnloadTarget(e.target.value)}
                  placeholder={residentNames[0] || 'Active resident model'}
                />
              </label>
            </div>
            <div>
              <button
                type="submit"
                className="nx-btn nx-btn-primary"
                disabled={busyAction === 'benchmark' || !selectedSuite}
              >
                <Play size={14} /> {busyAction === 'benchmark' ? 'Benchmarking…' : 'Run Benchmark'}
              </button>
            </div>
          </form>
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Frozen Evaluation Suites ({suites.length})</h2>
              <p>Cryptographically hashed benchmark tasks guarded against contamination</p>
            </div>
          </div>
          {suites.length ? (
            <div className="nx-stack">
              {suites.map(suite => {
                const tasks = parseJsonField<unknown[]>(suite.tasks, suite.tasks_json, [])
                return (
                  <article key={suite.id} className="nx-subcard nx-compact">
                    <div className="nx-section-head">
                      <strong>{suite.title}</strong>
                      <div className="nx-action-row">
                        <StatusPill label={suite.is_frozen ? 'FROZEN' : 'MUTABLE'} tone={suite.is_frozen ? 'cyan' : 'amber'} />
                        <span className="nx-mono nx-faint">v{suite.version}</span>
                      </div>
                    </div>
                    <p className="nx-muted">{suite.description}</p>
                    <small className="nx-mono nx-faint">
                      Tasks: {suite.task_count ?? tasks.length} · Exposed: {suite.exposed_count} · SHA-256:{' '}
                      {suite.suite_sha256 ? suite.suite_sha256.slice(0, 12) : '—'}
                    </small>
                  </article>
                )
              })}
            </div>
          ) : (
            <EmptyState
              icon={Swords}
              title="No frozen evaluation suites"
              description="Frozen benchmark suites will appear once the arena service initializes."
            />
          )}
        </section>
      </div>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Comparative Arena Results ({runs.length})</h2>
            <p>
              Real measured runs comparing <code>larp-engineer:v1</code> against general-purpose local models
            </p>
          </div>
        </div>
        {runs.length ? (
          <div className="nx-table-wrap">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Suite</th>
                  <th>Status</th>
                  <th>Composite</th>
                  <th>Pass / 1st Attempt</th>
                  <th>Speed & Latency</th>
                  <th>Peak VRAM</th>
                  <th>Contamination</th>
                </tr>
              </thead>
              <tbody>
                {runs.map(run => {
                  const isSpecialist = run.model_name.toLowerCase().includes('larp-engineer')
                  return (
                    <tr key={run.id} className={isSpecialist ? 'nx-row-highlight' : undefined}>
                      <td className="nx-mono">
                        <strong>{run.model_name}</strong>
                        {isSpecialist && <StatusPill label="SPECIALIST" tone="purple" />}
                      </td>
                      <td className="nx-mono">{run.suite_id}</td>
                      <td><StatusPill label={run.status} /></td>
                      <td className="nx-mono"><strong>{run.composite_score.toFixed(1)}</strong></td>
                      <td className="nx-mono">
                        {run.passed_count}/{run.task_count} ({(run.test_pass_rate * 100).toFixed(0)}%) · 1st: {run.first_attempt_passes}
                      </td>
                      <td className="nx-mono">
                        {run.avg_tokens_per_sec.toFixed(1)} tok/s · {run.avg_latency_ms.toFixed(0)} ms
                      </td>
                      <td className="nx-mono">{run.peak_vram_mb} MB</td>
                      <td>
                        {run.contaminated ? (
                          <StatusPill label="CONTAMINATED" tone="rose" />
                        ) : (
                          <StatusPill label="CLEAN" tone="emerald" />
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            icon={Swords}
            title="No benchmark runs recorded yet"
            description="Select a frozen evaluation suite and run benchmarks to compare models honestly."
          />
        )}
      </section>

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Discovered Local Models ({models.length})</h2>
              <p>Ollama catalog with license authorization & capability telemetry</p>
            </div>
            <Cpu size={16} />
          </div>
          {models.length ? (
            <div className="nx-table-wrap">
              <table className="nx-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Params / Quant</th>
                    <th>Size</th>
                    <th>License</th>
                    <th>Arena Score</th>
                  </tr>
                </thead>
                <tbody>
                  {models.map(model => (
                    <tr key={model.id} className={model.model_name.includes('larp-engineer') ? 'nx-row-highlight' : undefined}>
                      <td>
                        <strong className="nx-mono">{model.model_name}</strong>
                        <small>{model.family} · ctx {model.max_context_tokens}</small>
                      </td>
                      <td className="nx-mono">{model.parameter_size || '—'} / {model.quantization || '—'}</td>
                      <td className="nx-mono">{formatBytes(model.disk_bytes)}</td>
                      <td><StatusPill label={model.license_class} /></td>
                      <td className="nx-mono">{model.arena_composite_score.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState
              icon={Cpu}
              title="No local models cataloged"
              description="Click Discover Local Models to query the loopback Ollama service."
            />
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Corporation Routing Recommendations</h2>
              <p>Evidence-backed role routing guidance & active Nexus routing policies</p>
            </div>
            <ShieldAlert size={16} />
          </div>
          {recommendations.length || policies.length ? (
            <div className="nx-stack">
              {recommendations.map((rec, idx) => (
                <article key={idx} className="nx-subcard nx-compact">
                  <div className="nx-section-head">
                    <strong>{rec.corp_role || rec.title || rec.nexus_role_profile || rec.role_profile || rec.role || 'Role'}</strong>
                    <span className="nx-mono nx-cyan">{rec.recommended_model || rec.model_name || 'No eligible model'}</span>
                  </div>
                  <p className="nx-muted">{rec.reason || rec.rationale || 'Ranked by frozen arena composite performance'}</p>
                  <small className="nx-mono nx-faint">
                    Profile: {rec.nexus_role_profile || '—'} · Supervisor: {rec.supervisor_model || '—'} · Score:{' '}
                    {rec.score != null ? rec.score.toFixed(1) : '—'} ({rec.selection_basis || 'arena'})
                  </small>
                </article>
              ))}
              {policies.map(pol => (
                <article key={pol.id} className="nx-subcard nx-compact">
                  <div className="nx-section-head">
                    <span className="nx-mono">{pol.role_profile}</span>
                    <span className="nx-mono">{pol.preferred_model_name || 'Auto'}</span>
                  </div>
                  <small className="nx-faint">Supervisor: {pol.supervisor_model_name || '—'} · Min ctx: {pol.min_context}</small>
                </article>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={ShieldAlert}
              title="No routing recommendations yet"
              description="Discover models and run arena benchmarks to generate Corporation routing recommendations."
            />
          )}
        </section>
      </div>
    </div>
  )
}
