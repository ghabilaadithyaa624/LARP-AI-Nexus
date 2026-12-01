import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Database, GraduationCap, Play, Plus, RefreshCw, ShieldCheck } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type {
  Connection,
  TrainingCapabilities,
  TrainingDataset,
  TrainingGapAnalysis,
  TrainingJob,
} from '../types'

export function TrainingLabPage({ connection }: { connection: Connection }) {
  const [gaps, setGaps] = useState<TrainingGapAnalysis[]>([])
  const [datasets, setDatasets] = useState<TrainingDataset[]>([])
  const [capabilities, setCapabilities] = useState<TrainingCapabilities | null>(null)
  const [jobs, setJobs] = useState<TrainingJob[]>([])

  const [datasetName, setDatasetName] = useState('')
  const [purpose, setPurpose] = useState('sft')
  const [itemsJson, setItemsJson] = useState(
    JSON.stringify(
      [
        {
          family: 'typing',
          instruction: 'Add strict return type annotation in Python function',
          input: 'def add(a: int, b: int):\n    return a + b',
          output: 'def add(a: int, b: int) -> int:\n    return a + b',
        },
        {
          family: 'json_duplicate_keys',
          instruction: 'Detect duplicate JSON object keys using object_pairs_hook',
          input: 'raw = \'{"a": 1, "a": 2}\'',
          output: 'def reject_dups(pairs):\n    seen = set()\n    for k, _ in pairs:\n        if k in seen: raise ValueError(k)\n        seen.add(k)\n    return dict(pairs)',
        },
        {
          family: 'sqlite_transactions',
          instruction: 'Wrap SQLite mutation in atomic context and close cleanly',
          input: 'conn = sqlite3.connect(db_path)',
          output: 'with conn:\n    conn.execute("INSERT INTO logs(msg) VALUES (?)", (msg,))\nconn.close()',
        },
      ],
      null,
      2,
    ),
  )

  const [experimentName, setExperimentName] = useState('')
  const [selectedDatasetId, setSelectedDatasetId] = useState('')
  const [baseModel, setBaseModel] = useState('larp-engineer:v1')
  const [method, setMethod] = useState<'QLoRA' | 'LoRA' | 'DPO' | 'SFT'>('QLoRA')
  const [executionTarget, setExecutionTarget] = useState<'local_isolated' | 'colab_t4' | 'colab_cpu'>('local_isolated')

  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [gRes, dRes, cRes, jRes] = await Promise.all([
        api<unknown>(connection, '/nexus/training/gaps'),
        api<unknown>(connection, '/nexus/training/datasets'),
        api<TrainingCapabilities>(connection, '/nexus/training/capabilities'),
        api<unknown>(connection, '/nexus/training/jobs'),
      ])
      const gapList = asArray<TrainingGapAnalysis>(gRes, 'gaps', 'analyses', 'items')
      const dsList = asArray<TrainingDataset>(dRes, 'datasets', 'items')
      setGaps(gapList)
      setDatasets(dsList)
      setCapabilities(cRes)
      setJobs(asArray<TrainingJob>(jRes, 'jobs', 'items'))
      setSelectedDatasetId(prev => prev || dsList[0]?.id || '')
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  async function buildDataset(event: FormEvent) {
    event.preventDefault()
    if (!datasetName.trim()) return
    setBusy('dataset')
    setNotice('')
    setError('')
    try {
      const parsed = JSON.parse(itemsJson) as unknown
      if (!Array.isArray(parsed)) throw new Error('Dataset items must be a JSON array.')
      await api(
        connection,
        '/nexus/training/datasets',
        json('POST', { name: datasetName.trim(), purpose, items: parsed }),
      )
      setDatasetName('')
      setNotice('Dataset built with PII scan, deduplication, and deterministic train/val split.')
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  async function planJob(event: FormEvent) {
    event.preventDefault()
    if (!experimentName.trim() || !selectedDatasetId) return
    setBusy('job')
    setNotice('')
    setError('')
    try {
      await api(
        connection,
        '/nexus/training/jobs',
        json('POST', {
          experiment_name: experimentName.trim(),
          dataset_id: selectedDatasetId,
          base_model: baseModel.trim() || 'larp-engineer:v1',
          method,
          execution_target: executionTarget,
          requested_by: 'agent_prometheus',
        }),
      )
      setExperimentName('')
      setNotice('Training job planned and queued for Founder cryptographic approval.')
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Training Laboratory"
        subtitle="Specialist gap analysis for larp-engineer:v1, sanitized dataset factory, hardware/Colab gates, and approval-gated adapter training."
        actions={
          <button type="button" className="nx-btn" onClick={() => void load()}>
            <RefreshCw size={14} /> Refresh
          </button>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>larp-engineer:v1 Gap Analysis</h2>
              <p>Arena capability deficits & failure patterns guiding targeted LoRA/QLoRA datasets</p>
            </div>
            <GraduationCap size={16} />
          </div>
          {gaps.length ? (
            <div className="nx-stack">
              {gaps.map(gap => {
                const weak = parseJsonField<unknown[]>(gap.weak_capabilities as unknown[], gap.weak_capabilities_json, [])
                const patterns = parseJsonField<unknown[]>(gap.failure_patterns as unknown[], gap.failure_patterns_json, [])
                return (
                  <article key={gap.id} className="nx-subcard">
                    <div className="nx-section-head">
                      <strong className="nx-mono">{gap.target_model}</strong>
                      <StatusPill label={gap.recommended_method} tone="purple" />
                    </div>
                    <p className="nx-muted">{gap.summary}</p>
                    <dl className="nx-kv">
                      <div>
                        <dt>Weak Capabilities</dt>
                        <dd className="nx-mono">
                          {weak
                            .map(item => {
                              if (typeof item === 'string') return item
                              if (item && typeof item === 'object') {
                                const rec = item as Record<string, unknown>
                                const name = String(rec.capability ?? rec.name ?? 'unknown')
                                return rec.pass_rate != null
                                  ? `${name} (${Math.round(Number(rec.pass_rate) * 100)}%)`
                                  : name
                              }
                              return String(item)
                            })
                            .join(', ') || 'None detected'}
                        </dd>
                      </div>
                      <div><dt>Failure Patterns</dt><dd className="nx-mono">{patterns.map(String).join(', ') || 'None'}</dd></div>
                      <div><dt>Recommended Dataset Size</dt><dd>{gap.recommended_dataset_size} examples</dd></div>
                    </dl>
                  </article>
                )
              })}
            </div>
          ) : (
            <EmptyState
              icon={GraduationCap}
              title="No gap analyses recorded"
              description="Run Model Arena evaluations on larp-engineer:v1 to compute capability gap diagnostics."
            />
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Training Capabilities & Colab Gate Check</h2>
              <p>Read-only detection of LARP AI OS training_env, CUDA VRAM, and remote Colab policy</p>
            </div>
            <ShieldCheck size={16} />
          </div>
          {capabilities ? (
            <dl className="nx-kv">
              <div>
                <dt>CUDA / GPU</dt>
                <dd>
                  {capabilities.gpu_detected || capabilities.cuda_available
                    ? `${capabilities.gpu_name || 'NVIDIA GPU'} (${capabilities.vram_free_mb ?? '—'} free / ${capabilities.vram_total_mb ?? capabilities.vram_mb ?? '—'} MB)`
                    : 'GPU / CUDA unavailable'}
                </dd>
              </div>
              <div>
                <dt>Local Training Ready</dt>
                <dd>
                  <StatusPill
                    label={
                      capabilities.corp_training_env_readonly?.torch_cuda_available || capabilities.local_training_ready
                        ? 'READY'
                        : capabilities.corp_training_env_readonly?.python_exists
                          ? 'ENV FOUND'
                          : 'UNAVAILABLE'
                    }
                  />
                </dd>
              </div>
              <div>
                <dt>Corp training_env (Read-Only)</dt>
                <dd className="nx-mono">
                  {capabilities.corp_training_env_readonly?.python_exists || capabilities.corp_training_env_found
                    ? capabilities.corp_training_env_readonly?.path || capabilities.corp_training_env_path || 'Detected (ro)'
                    : 'Not detected'}
                </dd>
              </div>
              <div>
                <dt>Colab CLI / Gate</dt>
                <dd>
                  <StatusPill
                    label={capabilities.colab_cli_available || capabilities.colab_eligible ? 'ELIGIBLE' : 'LOCKED'}
                    tone={capabilities.colab_cli_available || capabilities.colab_eligible ? 'cyan' : 'amber'}
                  />
                </dd>
              </div>
              <div><dt>Free Disk Space</dt><dd className="nx-mono">{capabilities.free_disk_gb != null ? `${capabilities.free_disk_gb} GB` : '—'}</dd></div>
              <div><dt>Supported Methods</dt><dd className="nx-mono">{capabilities.supported_methods?.join(', ') || 'QLoRA, LoRA, DPO, SFT'}</dd></div>
            </dl>
          ) : (
            <p className="nx-faint">Loading capability telemetry…</p>
          )}
        </section>
      </div>

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Dataset Factory Builder</h2>
              <p>Automatic PII/secret scanning, deduplication & deterministic train/val split</p>
            </div>
            <Database size={16} />
          </div>
          <form className="nx-form-grid" onSubmit={buildDataset}>
            <div className="nx-form-row">
              <label className="nx-field">
                <span>Dataset Name</span>
                <input
                  type="text"
                  required
                  value={datasetName}
                  onChange={e => setDatasetName(e.target.value)}
                  placeholder="e.g., nexus-python-typing-sft-v1"
                />
              </label>
              <label className="nx-field">
                <span>Purpose</span>
                <select value={purpose} onChange={e => setPurpose(e.target.value)}>
                  <option value="sft">SFT</option>
                  <option value="dpo">DPO</option>
                  <option value="eval_holdout">Evaluation Holdout</option>
                </select>
              </label>
            </div>
            <label className="nx-field">
              <span>Training Examples (JSON Array)</span>
              <textarea rows={6} className="nx-mono" value={itemsJson} onChange={e => setItemsJson(e.target.value)} />
            </label>
            <div>
              <button type="submit" className="nx-btn nx-btn-primary" disabled={busy === 'dataset'}>
                <Plus size={14} /> {busy === 'dataset' ? 'Building Dataset…' : 'Build Sanitized Dataset'}
              </button>
            </div>
          </form>

          {datasets.length > 0 && (
            <div className="nx-table-wrap">
              <table className="nx-table">
                <thead>
                  <tr>
                    <th>Dataset</th>
                    <th>Classification</th>
                    <th>Examples</th>
                    <th>PII Clean</th>
                    <th>SHA-256</th>
                  </tr>
                </thead>
                <tbody>
                  {datasets.map(ds => {
                    const meta = parseJsonField<Record<string, unknown>>(ds.metadata, ds.metadata_json, {})
                    return (
                      <tr key={ds.id}>
                        <td>
                          <strong>{ds.name}</strong>
                          <small className="nx-mono">
                            split: {String(meta.train_count ?? '—')}/{String(meta.val_count ?? '—')} · deduped: {String(meta.duplicates_removed ?? 0)}
                          </small>
                        </td>
                        <td><StatusPill label={ds.classification} /></td>
                        <td className="nx-mono">{ds.example_count}</td>
                        <td><StatusPill label={ds.pii_scan_clean ? 'CLEAN' : 'BLOCKED'} tone={ds.pii_scan_clean ? 'emerald' : 'rose'} /></td>
                        <td className="nx-mono">{ds.dataset_sha256.slice(0, 12)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Plan Training Job (Founder Approval Gated)</h2>
              <p>Adapter training never updates base weights autonomously — requires Founder sign-off</p>
            </div>
            <Play size={16} />
          </div>
          <form className="nx-form-grid" onSubmit={planJob}>
            <label className="nx-field">
              <span>Experiment Name</span>
              <input
                type="text"
                required
                value={experimentName}
                onChange={e => setExperimentName(e.target.value)}
                placeholder="e.g., larp-engineer-v1-typing-qlora"
              />
            </label>
            <label className="nx-field">
              <span>Dataset</span>
              <select value={selectedDatasetId} onChange={e => setSelectedDatasetId(e.target.value)}>
                {datasets.length ? (
                  datasets.map(ds => (
                    <option key={ds.id} value={ds.id}>
                      {ds.name} ({ds.example_count} examples)
                    </option>
                  ))
                ) : (
                  <option value="">Create a dataset first</option>
                )}
              </select>
            </label>
            <div className="nx-form-row">
              <label className="nx-field">
                <span>Base Model</span>
                <input type="text" value={baseModel} onChange={e => setBaseModel(e.target.value)} />
              </label>
              <label className="nx-field">
                <span>Method</span>
                <select value={method} onChange={e => setMethod(e.target.value as 'QLoRA' | 'LoRA' | 'DPO' | 'SFT')}>
                  <option value="QLoRA">QLoRA</option>
                  <option value="LoRA">LoRA</option>
                  <option value="DPO">DPO</option>
                  <option value="SFT">SFT</option>
                </select>
              </label>
              <label className="nx-field">
                <span>Execution Target</span>
                <select
                  value={executionTarget}
                  onChange={e => setExecutionTarget(e.target.value as 'local_isolated' | 'colab_t4' | 'colab_cpu')}
                >
                  <option value="local_isolated">local_isolated</option>
                  <option value="colab_t4">colab_t4</option>
                  <option value="colab_cpu">colab_cpu</option>
                </select>
              </label>
            </div>
            <div>
              <button
                type="submit"
                className="nx-btn nx-btn-primary"
                disabled={busy === 'job' || !selectedDatasetId}
              >
                <Play size={14} /> {busy === 'job' ? 'Planning…' : 'Plan Training Job'}
              </button>
            </div>
          </form>

          {jobs.length ? (
            <div className="nx-table-wrap">
              <table className="nx-table">
                <thead>
                  <tr>
                    <th>Experiment</th>
                    <th>Method / Target</th>
                    <th>Status</th>
                    <th>Approval ID</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map(job => (
                    <tr key={job.id}>
                      <td>
                        <strong>{job.experiment_name}</strong>
                        <small className="nx-mono">{job.base_model}</small>
                      </td>
                      <td className="nx-mono">{job.method} · {job.execution_target}</td>
                      <td><StatusPill label={job.status} /></td>
                      <td className="nx-mono">{job.approval_id ? job.approval_id.slice(0, 10) : '—'}</td>
                      <td className="nx-mono">{formatTime(job.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState
              icon={GraduationCap}
              title="No training jobs planned yet"
              description="Build a clean dataset and plan an isolated adapter experiment above."
            />
          )}
        </section>
      </div>
    </div>
  )
}
