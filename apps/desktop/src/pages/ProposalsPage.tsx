import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  CheckCircle2,
  GitPullRequest,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  TestTube2,
} from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import { PROPOSAL_PIPELINE_STAGES } from '../types'
import type { Connection, ImprovementProposal } from '../types'

function stageProgressIndex(status: string): number {
  const s = status.toUpperCase()
  if (s === 'DRAFT') return 4
  if (s === 'VERIFICATION_FAILED') return 6
  if (s === 'VERIFIED_ISOLATED') return 10
  if (s === 'PENDING_APPROVAL') return 11
  if (s === 'APPROVED_STAGED' || s === 'EXPORTED') return 12
  if (s === 'ROLLED_BACK' || s === 'REJECTED') return 11
  return 2
}

export function ProposalsPage({ connection }: { connection: Connection }) {
  const [proposals, setProposals] = useState<ImprovementProposal[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [approvalIdInputs, setApprovalIdInputs] = useState<Record<string, string>>({})
  const [nonceInputs, setNonceInputs] = useState<Record<string, string>>({})

  const [title, setTitle] = useState('')
  const [problem, setProblem] = useState('')
  const [affectedFiles, setAffectedFiles] = useState('backend/intelligence/example.py')
  const [proposedDiff, setProposedDiff] = useState('--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-pass\n+return True')
  const [candidateEditsJson, setCandidateEditsJson] = useState('{}')
  const [expectedBenefits, setExpectedBenefits] = useState('')
  const [regressionRisks, setRegressionRisks] = useState('')
  const [rollbackInstructions, setRollbackInstructions] = useState('git checkout -- affected files and restore snapshot')

  const [busyKey, setBusyKey] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const resp = await api<unknown>(connection, '/nexus/proposals')
      const list = asArray<ImprovementProposal>(resp, 'proposals', 'items')
      setProposals(list)
      setSelectedId(prev => prev || list[0]?.id || '')
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  const selected = proposals.find(p => p.id === selectedId) ?? proposals[0] ?? null

  async function createProposal(event: FormEvent) {
    event.preventDefault()
    if (!title.trim() || !problem.trim()) return
    setBusyKey('create')
    setNotice('')
    setError('')
    try {
      const edits = JSON.parse(candidateEditsJson || '{}') as Record<string, unknown>
      const files = affectedFiles
        .split(/[\r\n,]+/)
        .map(s => s.trim())
        .filter(Boolean)
      const created = await api<ImprovementProposal>(
        connection,
        '/nexus/proposals',
        json('POST', {
          proposer_agent_id: 'agent_hephaestus',
          title: title.trim(),
          source_version: '1.0.0',
          source_commit: 'HEAD',
          problem_statement: problem.trim(),
          evidence: ['Isolated research & arena evidence'],
          affected_files: files,
          proposed_diff: proposedDiff,
          candidate_edits: edits,
          expected_benefits: expectedBenefits.trim() || 'Targeted reliability gain',
          regression_risks: regressionRisks.trim() || 'Low isolated scope',
          rollback_instructions: rollbackInstructions.trim(),
        }),
      )
      setTitle('')
      setProblem('')
      setNotice(`Proposal "${created.title}" created in isolated DRAFT stage.`)
      await load()
      if (created.id) setSelectedId(created.id)
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusyKey('')
    }
  }

  async function runAction(id: string, action: 'verify' | 'request-approval' | 'approve' | 'rollback') {
    setBusyKey(`${id}:${action}`)
    setNotice('')
    setError('')
    try {
      let body: Record<string, unknown> = {}
      if (action === 'approve') {
        const approvalId = (approvalIdInputs[id] ?? selected?.approval_id ?? '').trim()
        const approvalNonce = (nonceInputs[id] ?? '').trim()
        if (!approvalId || !approvalNonce) {
          throw new Error('Provide both Approval ID and the single-use Founder Approval Nonce to stage.')
        }
        body = { approval_id: approvalId, approval_nonce: approvalNonce, actor: 'founder' }
      }
      const res = await api<{
        approval_id?: string
        nonce?: string
        approval?: { id?: string; nonce?: string }
      }>(connection, `/nexus/proposals/${encodeURIComponent(id)}/${action}`, json('POST', body))
      const createdAprId = res.approval?.id ?? res.approval_id
      const createdNonce = res.approval?.nonce ?? res.nonce
      if (createdAprId) {
        setApprovalIdInputs(prev => ({ ...prev, [id]: createdAprId }))
      }
      if (createdNonce) {
        setNonceInputs(prev => ({ ...prev, [id]: createdNonce }))
      }
      setNotice(
        createdNonce
          ? `Proposal ${id} action "${action}" completed. Approval ID: ${createdAprId ?? 'issued'} · Single-use nonce: ${createdNonce}`
          : `Proposal ${id} action "${action}" completed.`,
      )
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusyKey('')
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Improvement Proposals"
        subtitle="12-stage isolated HEPHAESTUS engineering patch pipeline — never modifies LARP-AI-OS without Founder cryptographic approval."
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
            <h2>Create Improvement Proposal</h2>
            <p>Draft an evidence-backed patch specification for isolated worktree & ARGUS security testing</p>
          </div>
          <Plus size={16} />
        </div>
        <form className="nx-form-grid" onSubmit={createProposal}>
          <div className="nx-form-row">
            <label className="nx-field">
              <span>Proposal Title</span>
              <input
                type="text"
                required
                value={title}
                onChange={e => setTitle(e.target.value)}
                placeholder="e.g., Harden Corporation failure retry parser"
              />
            </label>
            <label className="nx-field">
              <span>Affected Files (comma or newline separated)</span>
              <input type="text" value={affectedFiles} onChange={e => setAffectedFiles(e.target.value)} />
            </label>
          </div>
          <label className="nx-field">
            <span>Problem Statement</span>
            <textarea rows={2} required value={problem} onChange={e => setProblem(e.target.value)} />
          </label>
          <div className="nx-split-2">
            <label className="nx-field">
              <span>Proposed Diff</span>
              <textarea rows={4} className="nx-mono" value={proposedDiff} onChange={e => setProposedDiff(e.target.value)} />
            </label>
            <label className="nx-field">
              <span>Candidate Edits JSON (rel_path → content)</span>
              <textarea rows={4} className="nx-mono" value={candidateEditsJson} onChange={e => setCandidateEditsJson(e.target.value)} />
            </label>
          </div>
          <div className="nx-form-row">
            <label className="nx-field">
              <span>Expected Benefits</span>
              <input type="text" value={expectedBenefits} onChange={e => setExpectedBenefits(e.target.value)} />
            </label>
            <label className="nx-field">
              <span>Regression Risks</span>
              <input type="text" value={regressionRisks} onChange={e => setRegressionRisks(e.target.value)} />
            </label>
            <label className="nx-field">
              <span>Rollback Instructions</span>
              <input type="text" value={rollbackInstructions} onChange={e => setRollbackInstructions(e.target.value)} />
            </label>
          </div>
          <div>
            <button type="submit" className="nx-btn nx-btn-primary" disabled={busyKey === 'create'}>
              <Plus size={14} /> {busyKey === 'create' ? 'Creating…' : 'Create Proposal'}
            </button>
          </div>
        </form>
      </section>

      <div className="nx-proposals-layout">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Proposals ({proposals.length})</h2>
              <p>Select a proposal to inspect all 12 pipeline stages</p>
            </div>
            <GitPullRequest size={16} />
          </div>
          {proposals.length ? (
            <div className="nx-note-list">
              {proposals.map(p => (
                <button
                  key={p.id}
                  type="button"
                  className={`nx-note-row ${selected?.id === p.id ? 'selected' : ''}`}
                  onClick={() => setSelectedId(p.id)}
                >
                  <div className="nx-note-row-top">
                    <strong>{p.title}</strong>
                    <StatusPill label={p.status} />
                  </div>
                  <small className="nx-mono nx-faint">
                    {p.proposer_agent_id} · {formatTime(p.updated_at)}
                  </small>
                </button>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={GitPullRequest}
              title="No improvement proposals yet"
              description="Create a proposal above or launch an IMPROVEMENT mission to stage verified diffs."
            />
          )}
        </section>

        <section className="nx-card">
          {selected ? (
            <div className="nx-stack">
              <div className="nx-section-head">
                <div>
                  <div className="nx-title-row">
                    <h2>{selected.title}</h2>
                    <StatusPill label={selected.status} />
                  </div>
                  <small className="nx-mono nx-faint">
                    ID: {selected.id} · Proposer: {selected.proposer_agent_id} · Reviewer: {selected.reviewer_agent_id || 'ARGUS pending'}
                  </small>
                </div>
                <div className="nx-action-row">
                  <button
                    type="button"
                    className="nx-btn"
                    disabled={Boolean(busyKey)}
                    onClick={() => void runAction(selected.id, 'verify')}
                  >
                    <TestTube2 size={14} /> Verify Isolated Worktree
                  </button>
                  <button
                    type="button"
                    className="nx-btn nx-btn-primary"
                    disabled={Boolean(busyKey)}
                    onClick={() => void runAction(selected.id, 'request-approval')}
                  >
                    <ShieldCheck size={14} /> Request Approval
                  </button>
                  <button
                    type="button"
                    className="nx-btn nx-btn-danger"
                    disabled={Boolean(busyKey)}
                    onClick={() => void runAction(selected.id, 'rollback')}
                  >
                    <RotateCcw size={14} /> Rollback
                  </button>
                </div>
              </div>

              <div>
                <strong className="nx-label">12-Stage Pipeline Tracker</strong>
                <div className="nx-pipeline-grid">
                  {PROPOSAL_PIPELINE_STAGES.map((stage, idx) => {
                    const reached = idx < stageProgressIndex(selected.status)
                    return (
                      <div key={stage} className={`nx-stage-chip ${reached ? 'reached' : ''}`}>
                        <CheckCircle2 size={12} />
                        <span className="nx-mono">{stage}</span>
                      </div>
                    )
                  })}
                </div>
              </div>

              <div className="nx-subcard">
                <strong className="nx-label">Stage 11–12: Founder Approval & Staging Gate</strong>
                <div className="nx-form-row">
                  <label className="nx-field">
                    <span>Approval ID</span>
                    <input
                      type="text"
                      className="nx-mono"
                      value={approvalIdInputs[selected.id] ?? selected.approval_id ?? ''}
                      onChange={e =>
                        setApprovalIdInputs(prev => ({ ...prev, [selected.id]: e.target.value }))
                      }
                      placeholder="Approval request ID"
                    />
                  </label>
                  <label className="nx-field">
                    <span>Single-Use Founder Nonce</span>
                    <input
                      type="text"
                      className="nx-mono"
                      value={nonceInputs[selected.id] ?? ''}
                      onChange={e =>
                        setNonceInputs(prev => ({ ...prev, [selected.id]: e.target.value }))
                      }
                      placeholder="Paste verified nonce from Approvals & Security"
                    />
                  </label>
                  <div className="nx-align-end">
                    <button
                      type="button"
                      className="nx-btn nx-btn-primary"
                      disabled={Boolean(busyKey)}
                      onClick={() => void runAction(selected.id, 'approve')}
                    >
                      Approve & Stage
                    </button>
                  </div>
                </div>
              </div>

              <dl className="nx-kv">
                <div><dt>Problem Statement</dt><dd>{selected.problem_statement}</dd></div>
                <div><dt>Affected Files</dt><dd className="nx-mono">{parseJsonField<string[]>(selected.affected_files, selected.affected_files_json, []).join(', ') || '—'}</dd></div>
                <div><dt>Worktree Path</dt><dd className="nx-mono">{selected.worktree_path || 'Not created yet'}</dd></div>
                <div><dt>Export Package</dt><dd className="nx-mono">{selected.export_package_path || 'Not staged'}</dd></div>
                <div><dt>Rollback Instructions</dt><dd>{selected.rollback_instructions || '—'}</dd></div>
              </dl>

              <div className="nx-code-box">
                <div className="nx-code-head"><span>Proposed Diff</span></div>
                <pre>{selected.proposed_diff || 'No diff supplied.'}</pre>
              </div>

              <div className="nx-split-3">
                <div className="nx-code-box">
                  <div className="nx-code-head"><span>Evidence</span></div>
                  <pre>{JSON.stringify(parseJsonField(selected.evidence, selected.evidence_json, []), null, 2)}</pre>
                </div>
                <div className="nx-code-box">
                  <div className="nx-code-head"><span>Security Review</span></div>
                  <pre>{JSON.stringify(parseJsonField(selected.security_review, selected.security_review_json, {}), null, 2)}</pre>
                </div>
                <div className="nx-code-box">
                  <div className="nx-code-head"><span>Test & Perf Results</span></div>
                  <pre>{JSON.stringify({
                    tests: parseJsonField(selected.test_results, selected.test_results_json, {}),
                    perf: parseJsonField(selected.perf_comparison, selected.perf_comparison_json, {}),
                  }, null, 2)}</pre>
                </div>
              </div>
            </div>
          ) : (
            <EmptyState
              icon={GitPullRequest}
              title="Select a proposal"
              description="Choose a proposal on the left to inspect diff, evidence, security scan, tests, and rollback details."
            />
          )}
        </section>
      </div>
    </div>
  )
}
