import { useCallback, useEffect, useMemo, useState } from 'react'
import { AlertOctagon, Bug, Play, RefreshCw } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import { FAILURE_TAXONOMY_CLASSES } from '../types'
import type {
  BridgeStatusResponse,
  Connection,
  CorpImportedProject,
  FailureInvestigation,
} from '../types'

export function FailureIntelligencePage({ connection }: { connection: Connection }) {
  const [investigations, setInvestigations] = useState<FailureInvestigation[]>([])
  const [corpProjects, setCorpProjects] = useState<CorpImportedProject[]>([])
  const [selectedProjectId, setSelectedProjectId] = useState('')
  const [useLiveLlm, setUseLiveLlm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [failRes, bridgeRes] = await Promise.all([
        api<unknown>(connection, '/nexus/failures'),
        api<BridgeStatusResponse>(connection, '/nexus/bridge/status'),
      ])
      const invs = asArray<FailureInvestigation>(failRes, 'investigations', 'items')
      const projs = asArray<CorpImportedProject>(bridgeRes.imported_projects ?? bridgeRes.projects, 'items')
      setInvestigations(invs)
      setCorpProjects(projs)
      setSelectedProjectId(prev => prev || projs[0]?.corp_project_id || projs[0]?.id || '')
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  const taxonomyCounts = useMemo(() => {
    const counts = new Map<string, number>()
    FAILURE_TAXONOMY_CLASSES.forEach(cls => counts.set(cls, 0))
    investigations.forEach(inv => {
      const classes = parseJsonField<string[]>(inv.failure_classes, inv.failure_classes_json, [])
      const all = classes.length ? classes : [inv.primary_class]
      all.forEach(cls => {
        if (counts.has(cls)) counts.set(cls, (counts.get(cls) ?? 0) + 1)
      })
    })
    return FAILURE_TAXONOMY_CLASSES.map(cls => ({ cls, count: counts.get(cls) ?? 0 }))
  }, [investigations])

  async function investigateProject(projectId: string) {
    if (!projectId) return
    setBusy(true)
    setNotice('')
    setError('')
    try {
      await api(
        connection,
        '/nexus/failures/investigate',
        json('POST', { project_id: projectId, use_live_llm: useLiveLlm }),
      )
      setNotice(`Completed failure investigation & isolated sandbox repro check for ${projectId}.`)
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Failure Intelligence"
        subtitle="14-class failure taxonomy, imported Corporation failure forensics, and isolated root-cause reproduction."
        actions={
          <button type="button" className="nx-btn" onClick={() => void load()}>
            <RefreshCw size={14} /> Refresh
          </button>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>14-Class Failure Taxonomy Breakdown</h2>
            <p>Measured counts from verified investigations (0 when uninvestigated)</p>
          </div>
          <AlertOctagon size={16} />
        </div>
        <div className="nx-taxonomy-grid">
          {taxonomyCounts.map(({ cls, count }) => (
            <div key={cls} className={`nx-taxonomy-cell ${count > 0 ? 'has-hits' : ''}`}>
              <span className="nx-mono">{cls}</span>
              <strong>{count}</strong>
            </div>
          ))}
        </div>
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Investigate Imported Corporation Project</h2>
            <p>Reproduce errors in an isolated workspace — zero mutations to LARP AI OS</p>
          </div>
          <Bug size={16} />
        </div>
        {corpProjects.length ? (
          <>
            <div className="nx-form-row">
              <label className="nx-field">
                <span>Imported Corporation Project</span>
                <select value={selectedProjectId} onChange={e => setSelectedProjectId(e.target.value)}>
                  {corpProjects.map(p => (
                    <option key={p.id} value={p.corp_project_id || p.id}>
                      {p.name} — {p.status} ({p.failed_task_count} failed tasks)
                    </option>
                  ))}
                </select>
              </label>
              <label className="nx-check-inline">
                <input type="checkbox" checked={useLiveLlm} onChange={e => setUseLiveLlm(e.target.checked)} />
                <span>Assist root-cause synthesis with local LLM</span>
              </label>
              <div className="nx-align-end">
                <button
                  type="button"
                  className="nx-btn nx-btn-primary"
                  disabled={busy || !selectedProjectId}
                  onClick={() => void investigateProject(selectedProjectId)}
                >
                  <Play size={14} /> {busy ? 'Investigating…' : 'Investigate Project'}
                </button>
              </div>
            </div>
            <div className="nx-table-wrap">
              <table className="nx-table">
                <thead>
                  <tr>
                    <th>Imported Corp Project</th>
                    <th>Status</th>
                    <th>Failed Tasks</th>
                    <th>Error Detail</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {corpProjects.map(p => {
                    const pid = p.corp_project_id || p.id
                    return (
                      <tr key={p.id}>
                        <td><strong>{p.name}</strong></td>
                        <td><StatusPill label={p.status || 'UNKNOWN'} /></td>
                        <td className="nx-mono">{p.failed_task_count} / {p.task_count}</td>
                        <td><small>{p.error_detail || 'No error detail recorded'}</small></td>
                        <td>
                          <button
                            type="button"
                            className="nx-btn nx-btn-xs"
                            disabled={busy}
                            onClick={() => void investigateProject(pid)}
                          >
                            Investigate
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <EmptyState
            icon={Bug}
            title="No imported Corporation failures available"
            description="Go to Corporation Connection and run Import Evidence to pull Corporation project execution logs."
          />
        )}
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Root-Cause & Isolated Reproduction Reports ({investigations.length})</h2>
            <p>Deterministic taxonomy classification, sandbox repro results, and linked Brain lessons</p>
          </div>
        </div>
        {investigations.length ? (
          <div className="nx-stack">
            {investigations.map(inv => {
              const classes = parseJsonField<string[]>(inv.failure_classes, inv.failure_classes_json, [])
              return (
                <article key={inv.id} className="nx-subcard">
                  <div className="nx-section-head">
                    <div>
                      <div className="nx-title-row">
                        <h3>{inv.source_project_name || inv.source_project_id}</h3>
                        <StatusPill label={inv.primary_class} tone="rose" />
                        <StatusPill label={inv.verification_status} />
                        <StatusPill
                          label={inv.reproduced_in_sandbox ? 'REPRODUCED' : 'NOT REPRODUCED'}
                          tone={inv.reproduced_in_sandbox ? 'emerald' : 'muted'}
                        />
                      </div>
                      <small className="nx-mono nx-faint">
                        Classes: {(classes.length ? classes : [inv.primary_class]).join(', ')} · {formatTime(inv.created_at)}
                      </small>
                    </div>
                  </div>
                  <div className="nx-split-2">
                    <div>
                      <strong className="nx-label">Root Cause</strong>
                      <p className="nx-muted">{inv.root_cause || 'Pending analysis'}</p>
                    </div>
                    <div>
                      <strong className="nx-label">Isolated Sandbox Reproduction Summary</strong>
                      <p className="nx-muted">{inv.repro_summary || 'No sandbox reproduction summary recorded'}</p>
                    </div>
                  </div>
                  {inv.strategy && <small className="nx-faint">Strategy: {inv.strategy}</small>}
                </article>
              )
            })}
          </div>
        ) : (
          <EmptyState
            icon={AlertOctagon}
            title="No failure investigations yet"
            description="Select an imported Corporation project above and click Investigate Project."
          />
        )}
      </section>
    </div>
  )
}
