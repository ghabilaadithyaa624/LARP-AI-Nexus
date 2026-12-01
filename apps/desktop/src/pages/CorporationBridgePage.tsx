import { useCallback, useEffect, useState } from 'react'
import { Database, Download, Lock, RefreshCw } from 'lucide-react'
import { api, asArray, formatTime, getError, json } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type {
  BridgeDiscovery,
  BridgeStatusResponse,
  Connection,
  CorpImportedEval,
  CorpImportedProject,
} from '../types'

export function CorporationBridgePage({ connection }: { connection: Connection }) {
  const [statusData, setStatusData] = useState<BridgeStatusResponse | null>(null)
  const [includeSourceSnapshot, setIncludeSourceSnapshot] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const resp = await api<BridgeStatusResponse>(connection, '/nexus/bridge/status')
      setStatusData(resp)
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  async function handleImport() {
    setBusy(true)
    setNotice('')
    setError('')
    try {
      await api(
        connection,
        '/nexus/bridge/import',
        json('POST', { include_source_snapshot: includeSourceSnapshot }),
      )
      setNotice('Read-only Corporation evidence import completed.')
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy(false)
    }
  }

  const discovery: BridgeDiscovery = statusData?.discovery ?? statusData?.status ?? {}
  const projects = asArray<CorpImportedProject>(statusData?.imported_projects ?? statusData?.projects, 'items')
  const evals = asArray<CorpImportedEval>(statusData?.imported_evals ?? statusData?.evals, 'items')
  const models = asArray<Record<string, unknown>>(statusData?.imported_models ?? statusData?.models, 'items')

  const corpConnected = Boolean(discovery.corp_db_exists || discovery.db_exists)

  return (
    <div className="nx-page">
      <PageHeader
        title="Corporation Connection"
        subtitle="Strictly read-only bridge to LARP AI Corporation (LARP AI OS) repository, SQLite workspace, and evaluations."
        badge={<StatusPill label={corpConnected ? 'READ-ONLY CONNECTED' : discovery.repo_exists ? 'REPO DISCOVERED' : 'INSPECTING'} tone="emerald" />}
        actions={
          <div className="nx-action-row">
            <button type="button" className="nx-btn" onClick={() => void load()}>
              <RefreshCw size={14} /> Refresh
            </button>
            <button type="button" className="nx-btn nx-btn-primary" disabled={busy} onClick={() => void handleImport()}>
              <Download size={14} /> {busy ? 'Importing…' : 'Import Evidence'}
            </button>
          </div>
        }
      />

      <div className="nx-guarantee-banner">
        <Lock size={16} />
        <div>
          <strong>Strict Read-Only Corporation Protection Guarantee</strong>
          <p>
            LARP AI Nexus opens Corporation SQLite databases exclusively with <code>mode=ro</code> URI locks and never writes to{' '}
            <code>LARP-AI-OS</code>, <code>workspace.sqlite3</code>, <code>LARP-Corporation-Brain</code>, or live Corporation binaries.
          </p>
        </div>
      </div>

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Discovered Corporation Environment</h2>
            <p>Live inspection of local Corporation repository and %LOCALAPPDATA%\LARP\LARP AI OS</p>
          </div>
          <label className="nx-check-inline">
            <input
              type="checkbox"
              checked={includeSourceSnapshot}
              onChange={e => setIncludeSourceSnapshot(e.target.checked)}
            />
            <span>Copy isolated source snapshot during import</span>
          </label>
        </div>
        <div className="nx-split-2">
          <dl className="nx-kv">
            <div><dt>Installed App Version</dt><dd>{discovery.installed_version || discovery.readme_version || 'Not detected'}</dd></div>
            <div><dt>Installed Executable</dt><dd className="nx-mono">{discovery.installed_exe?.path || discovery.installed_exe_path || '—'}</dd></div>
            <div><dt>Repository Path</dt><dd className="nx-mono">{discovery.repo_path || '—'}</dd></div>
            <div><dt>Git Branch / HEAD</dt><dd className="nx-mono">{discovery.git_branch || '—'} @ {discovery.git_head ? String(discovery.git_head).slice(0, 12) : '—'} {discovery.git_dirty ? `(${discovery.git_changed_files ?? ''} dirty)` : ''}</dd></div>
          </dl>
          <dl className="nx-kv">
            <div><dt>Corporation DB Path</dt><dd className="nx-mono">{discovery.corp_db_path || '—'}</dd></div>
            <div><dt>DB Schema User Version</dt><dd>{discovery.corp_db_user_version != null ? `user_version ${discovery.corp_db_user_version}` : '—'}</dd></div>
            <div><dt>Live Counts (Projects / Models / Evals)</dt><dd>{`${discovery.counts?.projects ?? discovery.project_count ?? 0} / ${discovery.counts?.model_versions ?? discovery.model_count ?? 0} / ${discovery.counts?.model_eval_runs ?? discovery.eval_count ?? 0}`}</dd></div>
            <div><dt>Corp Brain Notes</dt><dd>{discovery.brain_note_count ?? 0}</dd></div>
          </dl>
        </div>
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Imported Corporation Projects ({projects.length})</h2>
            <p>Historical execution profiles, failures, and token consumption imported into Nexus</p>
          </div>
        </div>
        {projects.length ? (
          <div className="nx-table-wrap">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Status</th>
                  <th>Profile</th>
                  <th>Tasks (Failed)</th>
                  <th>Tokens</th>
                  <th>Imported</th>
                </tr>
              </thead>
              <tbody>
                {projects.map(p => (
                  <tr key={p.id}>
                    <td>
                      <strong>{p.name}</strong>
                      <small>{p.error_detail || p.final_summary || p.objective}</small>
                    </td>
                    <td><StatusPill label={p.status || 'UNKNOWN'} /></td>
                    <td className="nx-mono">{p.execution_profile || '—'}</td>
                    <td>{p.task_count} ({p.failed_task_count})</td>
                    <td className="nx-mono">{p.tokens_used.toLocaleString()}</td>
                    <td className="nx-mono">{formatTime(p.imported_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            icon={Database}
            title="No imported Corporation projects yet"
            description="Click Import Evidence above to snapshot Corporation projects, models, and eval records read-only."
          />
        )}
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Imported Corporation Evaluations ({evals.length}) & Models ({models.length})</h2>
            <p>Historical quality scores, pass rates, and model benchmarks from LARP AI OS</p>
          </div>
        </div>
        {evals.length ? (
          <div className="nx-table-wrap">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Role</th>
                  <th>Suite</th>
                  <th>Composite</th>
                  <th>Code / Test Pass</th>
                  <th>Latency / TPS</th>
                </tr>
              </thead>
              <tbody>
                {evals.map(ev => (
                  <tr key={ev.id}>
                    <td className="nx-mono"><strong>{ev.model_ref}</strong></td>
                    <td>{ev.model_role || '—'}</td>
                    <td className="nx-mono">{ev.suite_version || ev.source_table || '—'}</td>
                    <td className="nx-mono">{ev.composite_score.toFixed(1)}</td>
                    <td className="nx-mono">{`${(ev.code_pass_rate * 100).toFixed(0)}% / ${(ev.test_pass_rate * 100).toFixed(0)}%`}</td>
                    <td className="nx-mono">{`${ev.avg_latency_ms.toFixed(0)} ms · ${ev.tokens_per_sec != null ? `${ev.tokens_per_sec.toFixed(1)} tok/s` : '—'}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            icon={Database}
            title="No imported Corporation evaluations yet"
            description="Run Import Evidence to populate Corporation evaluation baselines and model telemetry."
          />
        )}
      </section>
    </div>
  )
}
