import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { FlaskConical, Play, Plus, RefreshCw } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type { Connection, ResearchExperiment } from '../types'

export function ResearchLabPage({ connection }: { connection: Connection }) {
  const [experiments, setExperiments] = useState<ResearchExperiment[]>([])
  const [title, setTitle] = useState('')
  const [hypothesis, setHypothesis] = useState('')
  const [sourcesText, setSourcesText] = useState('')
  const [assumptionsText, setAssumptionsText] = useState('')
  const [limitationsText, setLimitationsText] = useState('')
  const [baselineCode, setBaselineCode] = useState('def solve(x):\n    return x\n\nassert solve(2) == 2')
  const [candidateCode, setCandidateCode] = useState('def solve(x):\n    return x * 1\n\nassert solve(2) == 2')
  const [busyId, setBusyId] = useState('')
  const [creating, setCreating] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const resp = await api<unknown>(connection, '/nexus/research')
      setExperiments(asArray<ResearchExperiment>(resp, 'experiments', 'items'))
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  const splitLines = (text: string) =>
    text
      .split(/\r?\n/)
      .map(s => s.trim())
      .filter(Boolean)

  async function handleCreate(event: FormEvent) {
    event.preventDefault()
    if (!title.trim() || !hypothesis.trim()) return
    setCreating(true)
    setNotice('')
    setError('')
    try {
      await api(
        connection,
        '/nexus/research/experiments',
        json('POST', {
          title: title.trim(),
          hypothesis: hypothesis.trim(),
          sources: splitLines(sourcesText),
          assumptions: splitLines(assumptionsText),
          limitations: splitLines(limitationsText),
          baseline_code: baselineCode,
          candidate_code: candidateCode,
          agent_id: 'agent_prometheus',
        }),
      )
      setTitle('')
      setHypothesis('')
      setSourcesText('')
      setAssumptionsText('')
      setLimitationsText('')
      setNotice('Experiment created under PROMETHEUS registry.')
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setCreating(false)
    }
  }

  async function runExperiment(expId: string) {
    setBusyId(expId)
    setNotice('')
    setError('')
    try {
      await api(connection, `/nexus/research/experiments/${encodeURIComponent(expId)}/run`, json('POST', {}))
      setNotice(`Executed sandboxed baseline vs candidate verification for ${expId}.`)
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusyId('')
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Research Laboratory"
        subtitle="PROMETHEUS hypothesis-driven sandbox experiments comparing baseline vs candidate implementations with explicit assumptions & limitations."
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
            <h2>Create PROMETHEUS Experiment</h2>
            <p>All research code runs inside jailed Python sandboxes (`--nexus-sandbox-py`) — never touching live Corporation state</p>
          </div>
          <Plus size={16} />
        </div>
        <form className="nx-form-grid" onSubmit={handleCreate}>
          <label className="nx-field">
            <span>Experiment Title</span>
            <input
              type="text"
              required
              value={title}
              onChange={e => setTitle(e.target.value)}
              placeholder="e.g., AST-guided test retry reduces syntax defects"
            />
          </label>
          <label className="nx-field">
            <span>Hypothesis</span>
            <input
              type="text"
              required
              value={hypothesis}
              onChange={e => setHypothesis(e.target.value)}
              placeholder="Measurable claim to test against baseline code"
            />
          </label>
          <div className="nx-form-row">
            <label className="nx-field">
              <span>Sources (1 per line)</span>
              <textarea rows={2} value={sourcesText} onChange={e => setSourcesText(e.target.value)} placeholder="Internal benchmark ID or paper reference" />
            </label>
            <label className="nx-field">
              <span>Assumptions (1 per line)</span>
              <textarea rows={2} value={assumptionsText} onChange={e => setAssumptionsText(e.target.value)} placeholder="Deterministic input constraints" />
            </label>
            <label className="nx-field">
              <span>Limitations (1 per line)</span>
              <textarea rows={2} value={limitationsText} onChange={e => setLimitationsText(e.target.value)} placeholder="Out-of-scope edge cases" />
            </label>
          </div>
          <div className="nx-split-2">
            <label className="nx-field">
              <span>Baseline Code (Python)</span>
              <textarea rows={5} className="nx-mono" value={baselineCode} onChange={e => setBaselineCode(e.target.value)} />
            </label>
            <label className="nx-field">
              <span>Candidate Code (Python)</span>
              <textarea rows={5} className="nx-mono" value={candidateCode} onChange={e => setCandidateCode(e.target.value)} />
            </label>
          </div>
          <div>
            <button type="submit" className="nx-btn nx-btn-primary" disabled={creating}>
              <Plus size={14} /> {creating ? 'Creating…' : 'Create Experiment'}
            </button>
          </div>
        </form>
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>PROMETHEUS Experiments ({experiments.length})</h2>
            <p>Experimental evidence, baseline/candidate outputs, and ARGUS audit status</p>
          </div>
        </div>
        {experiments.length ? (
          <div className="nx-stack">
            {experiments.map(exp => {
              const sources = parseJsonField<string[]>(exp.sources, exp.sources_json, [])
              const assumptions = parseJsonField<string[]>(exp.assumptions, exp.assumptions_json, [])
              const limitations = parseJsonField<string[]>(exp.limitations, exp.limitations_json, [])
              return (
                <article key={exp.id} className="nx-card nx-subcard">
                  <div className="nx-section-head">
                    <div>
                      <div className="nx-title-row">
                        <h3>{exp.title}</h3>
                        <StatusPill label={exp.status} />
                        {Boolean(exp.verified_by_argus) && <StatusPill label="ARGUS VERIFIED" tone="emerald" />}
                      </div>
                      <p className="nx-muted">{exp.hypothesis}</p>
                    </div>
                    <button
                      type="button"
                      className="nx-btn nx-btn-primary"
                      disabled={busyId === exp.id}
                      onClick={() => void runExperiment(exp.id)}
                    >
                      <Play size={14} /> {busyId === exp.id ? 'Running…' : 'Run Experiment'}
                    </button>
                  </div>
                  <div className="nx-split-3">
                    <div>
                      <strong className="nx-label">Sources</strong>
                      {sources.length ? <ul className="nx-list">{sources.map((s, i) => <li key={i}>{s}</li>)}</ul> : <p className="nx-faint">None recorded</p>}
                    </div>
                    <div>
                      <strong className="nx-label">Assumptions</strong>
                      {assumptions.length ? <ul className="nx-list">{assumptions.map((s, i) => <li key={i}>{s}</li>)}</ul> : <p className="nx-faint">None recorded</p>}
                    </div>
                    <div>
                      <strong className="nx-label">Limitations</strong>
                      {limitations.length ? <ul className="nx-list">{limitations.map((s, i) => <li key={i}>{s}</li>)}</ul> : <p className="nx-faint">None recorded</p>}
                    </div>
                  </div>
                  <div className="nx-split-2">
                    <div className="nx-code-box">
                      <div className="nx-code-head">
                        <span>Baseline Evidence</span>
                        <StatusPill label={exp.baseline_passed ? 'PASSED' : 'NOT PASSED'} tone={exp.baseline_passed ? 'emerald' : 'muted'} />
                      </div>
                      <pre>{exp.baseline_output || exp.baseline_code || 'No output recorded yet.'}</pre>
                    </div>
                    <div className="nx-code-box">
                      <div className="nx-code-head">
                        <span>Candidate Evidence</span>
                        <StatusPill label={exp.candidate_passed ? 'PASSED' : 'NOT PASSED'} tone={exp.candidate_passed ? 'emerald' : 'muted'} />
                      </div>
                      <pre>{exp.candidate_output || exp.candidate_code || 'No output recorded yet.'}</pre>
                    </div>
                  </div>
                  <small className="nx-faint nx-mono">By {exp.created_by} · {formatTime(exp.created_at)}</small>
                </article>
              )
            })}
          </div>
        ) : (
          <EmptyState
            icon={FlaskConical}
            title="No experiments registered yet"
            description="Create a hypothesis experiment above and execute it in the isolated sandbox."
          />
        )}
      </section>
    </div>
  )
}
