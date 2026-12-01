import { useCallback, useEffect, useState } from 'react'
import { Check, Lock, RefreshCw, ShieldAlert, ShieldCheck, X } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type { ApprovalRequest, AuditChainReport, AuditEntry, Connection, PermissionPolicy } from '../types'

export function SecurityApprovalsPage({
  connection,
  onRefreshShell,
}: {
  connection: Connection
  onRefreshShell: () => Promise<void>
}) {
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([])
  const [policies, setPolicies] = useState<PermissionPolicy[]>([])
  const [auditReport, setAuditReport] = useState<AuditChainReport | null>(null)
  const [notesById, setNotesById] = useState<Record<string, string>>({})
  const [nonceInputsById, setNonceInputsById] = useState<Record<string, string>>({})
  const [issuedNonces, setIssuedNonces] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [appRes, polRes, audRes] = await Promise.all([
        api<unknown>(connection, '/nexus/approvals'),
        api<unknown>(connection, '/nexus/security/policies'),
        api<AuditChainReport>(connection, '/nexus/security/audit'),
      ])
      setApprovals(asArray<ApprovalRequest>(appRes, 'approvals', 'requests', 'items'))
      setPolicies(asArray<PermissionPolicy>(polRes, 'policies', 'items'))
      setAuditReport(audRes)
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  async function decideApproval(id: string, approved: boolean) {
    setBusy(`${id}:${approved ? 'approve' : 'reject'}`)
    setNotice('')
    setError('')
    try {
      const nonceInput = (nonceInputsById[id] ?? '').trim()
      const baseNote = (notesById[id] ?? '').trim()
      const combinedNote = nonceInput
        ? `${baseNote ? `${baseNote} · ` : ''}nonce-ref:${nonceInput.slice(0, 12)}`
        : baseNote
      const res = await api<{ nonce?: string; approval_nonce?: string; status?: string }>(
        connection,
        `/nexus/approvals/${encodeURIComponent(id)}/decide`,
        json('POST', {
          approved,
          note: combinedNote,
          actor: 'founder',
        }),
      )
      const returnedNonce = res.nonce ?? res.approval_nonce
      if (returnedNonce) {
        setIssuedNonces(prev => ({ ...prev, [id]: returnedNonce }))
      }
      setNotice(
        approved
          ? `Approval ${id} signed by Founder.${returnedNonce ? ` Single-use nonce: ${returnedNonce}` : ''}`
          : `Approval ${id} rejected by Founder.`,
      )
      await Promise.all([load(), onRefreshShell()])
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  async function togglePermission(policy: PermissionPolicy) {
    setBusy(`perm:${policy.agent_id}:${policy.permission}`)
    setNotice('')
    setError('')
    try {
      await api(
        connection,
        '/nexus/security/revoke',
        json('POST', {
          agent_id: policy.agent_id,
          permission: policy.permission,
          reason: policy.granted ? 'Founder revoked via Approvals & Security' : 'Founder permission toggle',
        }),
      )
      setNotice(`Updated permission ${policy.permission} for ${policy.agent_id}.`)
      await load()
    } catch (err) {
      setError(getError(err))
    } finally {
      setBusy('')
    }
  }

  const auditEntries = asArray<AuditEntry>(auditReport?.entries ?? auditReport?.items, 'entries', 'items')

  return (
    <div className="nx-page">
      <PageHeader
        title="Approvals & Security"
        subtitle="Founder cryptographic approval gates, 5-agent least-privilege permission matrix, and SHA-256 hash-chained audit ledger."
        badge={
          auditReport ? (
            <StatusPill
              label={auditReport.valid ? 'AUDIT CHAIN VALID' : 'AUDIT CHAIN BROKEN'}
              tone={auditReport.valid ? 'emerald' : 'rose'}
            />
          ) : undefined
        }
        actions={
          <button type="button" className="nx-btn" onClick={() => void load()}>
            <RefreshCw size={14} /> Verify & Refresh
          </button>
        }
      />

      <div className="nx-guarantee-banner">
        <Lock size={16} />
        <div>
          <strong>Core Nexus Security Guarantees</strong>
          <p>
            Read-only Corporation access (`mode=ro`) · Zero autonomous code patches or weight changes · Single-use SHA-256 approval nonces · Jailed sandbox execution · Tamper-evident hash-chained audit log.
          </p>
        </div>
      </div>

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Founder Approval Requests ({approvals.length})</h2>
            <p>Verify exact payload SHA-256 hashes before signing or rejecting sensitive actions</p>
          </div>
          <ShieldCheck size={16} />
        </div>
        {approvals.length ? (
          <div className="nx-stack">
            {approvals.map(req => {
              const payload = parseJsonField<Record<string, unknown>>(req.payload, req.payload_json, {})
              const nonceVal = issuedNonces[req.id] ?? req.nonce ?? req.approval_nonce
              const isPending = req.status.toUpperCase() === 'PENDING'
              return (
                <article key={req.id} className="nx-subcard">
                  <div className="nx-section-head">
                    <div>
                      <div className="nx-title-row">
                        <h3>{req.title}</h3>
                        <StatusPill label={req.status} />
                        <StatusPill label={req.action_type} tone="indigo" />
                      </div>
                      <small className="nx-mono nx-faint">
                        ID: {req.id} · Requested by {req.requested_by} · {formatTime(req.created_at)}
                      </small>
                    </div>
                    {isPending && (
                      <div className="nx-action-row">
                        <button
                          type="button"
                          className="nx-btn nx-btn-primary"
                          disabled={Boolean(busy)}
                          onClick={() => void decideApproval(req.id, true)}
                        >
                          <Check size={14} /> Approve
                        </button>
                        <button
                          type="button"
                          className="nx-btn nx-btn-danger"
                          disabled={Boolean(busy)}
                          onClick={() => void decideApproval(req.id, false)}
                        >
                          <X size={14} /> Reject
                        </button>
                      </div>
                    )}
                  </div>

                  {req.description && <p className="nx-muted">{req.description}</p>}

                  <dl className="nx-kv">
                    <div><dt>Payload SHA-256</dt><dd className="nx-mono">{req.payload_sha256 || '—'}</dd></div>
                    <div><dt>Single-Use Nonce</dt><dd className="nx-mono">{nonceVal || (req.consumed ? 'Consumed' : 'Issued upon approval')}</dd></div>
                  </dl>

                  {isPending && (
                    <div className="nx-split-2">
                      <label className="nx-field">
                        <span>Nonce Verification Input (optional)</span>
                        <input
                          type="text"
                          className="nx-mono"
                          value={nonceInputsById[req.id] ?? ''}
                          onChange={e => setNonceInputsById(prev => ({ ...prev, [req.id]: e.target.value }))}
                          placeholder="Paste single-use nonce reference if issued..."
                        />
                      </label>
                      <label className="nx-field">
                        <span>Founder Decision Note</span>
                        <input
                          type="text"
                          value={notesById[req.id] ?? ''}
                          onChange={e => setNotesById(prev => ({ ...prev, [req.id]: e.target.value }))}
                          placeholder="Optional decision note recorded in audit log..."
                        />
                      </label>
                    </div>
                  )}

                  <div className="nx-code-box">
                    <div className="nx-code-head"><span>Action Payload</span></div>
                    <pre>{JSON.stringify(payload, null, 2)}</pre>
                  </div>
                </article>
              )
            })}
          </div>
        ) : (
          <EmptyState
            icon={ShieldCheck}
            title="No approval requests queued"
            description="Proposal staging, training jobs, and Corporation exports will request Founder sign-off here."
          />
        )}
      </section>

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>5-Agent Least-Privilege Permission Matrix</h2>
              <p>Founder can revoke agent capabilities immediately</p>
            </div>
            <ShieldAlert size={16} />
          </div>
          {policies.length ? (
            <div className="nx-table-wrap">
              <table className="nx-table">
                <thead>
                  <tr>
                    <th>Agent</th>
                    <th>Permission</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {policies.map(pol => (
                    <tr key={`${pol.agent_id}:${pol.permission}`}>
                      <td className="nx-mono">{pol.agent_id}</td>
                      <td className="nx-mono">{pol.permission}</td>
                      <td>
                        <StatusPill
                          label={pol.granted ? 'GRANTED' : 'REVOKED'}
                          tone={pol.granted ? 'emerald' : 'rose'}
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className="nx-btn nx-btn-xs nx-btn-danger"
                          disabled={!pol.granted || Boolean(busy)}
                          onClick={() => void togglePermission(pol)}
                        >
                          Revoke
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState
              icon={ShieldAlert}
              title="No policies loaded"
              description="Agent permission policies will populate once initialized."
            />
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Audit Chain Integrity Verifier</h2>
              <p>
                Entries checked: {auditReport?.total_entries ?? auditReport?.checked ?? auditEntries.length} ·{' '}
                {auditReport?.valid ? 'All SHA-256 links intact' : auditReport?.reason || 'Verification pending'}
              </p>
            </div>
          </div>
          {auditEntries.length ? (
            <div className="nx-stream">
              {auditEntries.slice(0, 30).map(entry => (
                <article key={entry.event_id} className="nx-stream-item">
                  <div className="nx-stream-meta">
                    <span className="nx-mono">#{entry.seq}</span>
                    <StatusPill label={entry.category} />
                    <strong className="nx-mono">{entry.actor}</strong>
                    <time>{formatTime(entry.created_at)}</time>
                  </div>
                  <p>
                    {entry.action} {entry.target_ref ? `→ ${entry.target_ref}` : ''}
                  </p>
                  <small className="nx-mono nx-faint">hash: {entry.entry_hash.slice(0, 18)}…</small>
                </article>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={Lock}
              title="No audit events recorded"
              description="Tamper-evident hash-chained events appear here."
            />
          )}
        </section>
      </div>
    </div>
  )
}
