import { useCallback, useEffect, useMemo, useState } from 'react'
import { CheckCircle2, RefreshCw, ShieldCheck, Wrench } from 'lucide-react'
import { api, asArray, formatTime, getError, json, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type { Connection, EngineeringSkill } from '../types'

export function SkillFactoryPage({ connection }: { connection: Connection }) {
  const [skills, setSkills] = useState<EngineeringSkill[]>([])
  const [categoryFilter, setCategoryFilter] = useState('ALL')
  const [busyId, setBusyId] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const resp = await api<unknown>(connection, '/nexus/skills')
      setSkills(asArray<EngineeringSkill>(resp, 'skills', 'items'))
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  const categories = useMemo(() => {
    const set = new Set(skills.map(s => s.category).filter(Boolean))
    return ['ALL', ...Array.from(set).sort()]
  }, [skills])

  const filtered = useMemo(
    () => (categoryFilter === 'ALL' ? skills : skills.filter(s => s.category === categoryFilter)),
    [skills, categoryFilter],
  )

  async function verifySkill(skillId: string) {
    setBusyId(skillId)
    setNotice('')
    setError('')
    try {
      await api(connection, `/nexus/skills/${encodeURIComponent(skillId)}/verify`, json('POST', {}))
      setNotice(`ARGUS completed independent verification for skill ${skillId}.`)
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
        title="Engineering Skill Factory"
        subtitle="Versioned engineering procedures, typed input/output contracts, provenance, and ARGUS independent verification."
        badge={<StatusPill label={`${skills.length} SKILLS`} tone="purple" />}
        actions={
          <button type="button" className="nx-btn" onClick={() => void load()}>
            <RefreshCw size={14} /> Refresh
          </button>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <div className="nx-filter-bar">
        {categories.map(cat => (
          <button
            key={cat}
            type="button"
            className={`nx-chip-btn ${categoryFilter === cat ? 'selected' : ''}`}
            onClick={() => setCategoryFilter(cat)}
          >
            {cat}
          </button>
        ))}
      </div>

      {filtered.length ? (
        <div className="nx-cards-grid">
          {filtered.map(skill => {
            const preconditions = parseJsonField<string[]>(skill.preconditions, skill.preconditions_json, [])
            const permissions = parseJsonField<string[]>(skill.required_permissions, skill.required_permissions_json, [])
            const inputContract = parseJsonField<Record<string, unknown>>(skill.input_contract, skill.input_contract_json, {})
            const outputContract = parseJsonField<Record<string, unknown>>(skill.output_contract, skill.output_contract_json, {})
            const limitations = parseJsonField<string[]>(skill.known_limitations, skill.known_limitations_json, [])
            const history = parseJsonField<unknown[]>(skill.performance_history, skill.performance_history_json, [])

            return (
              <article key={skill.id} className="nx-card nx-subcard">
                <div className="nx-section-head">
                  <div>
                    <div className="nx-title-row">
                      <h3>{skill.title}</h3>
                      <StatusPill label={skill.argus_status} />
                    </div>
                    <small className="nx-mono nx-faint">
                      {skill.category} · v{skill.version} · {skill.id}
                    </small>
                  </div>
                  <button
                    type="button"
                    className="nx-btn nx-btn-primary"
                    disabled={busyId === skill.id}
                    onClick={() => void verifySkill(skill.id)}
                  >
                    <ShieldCheck size={14} /> {busyId === skill.id ? 'Verifying…' : 'ARGUS Independent Verify'}
                  </button>
                </div>

                <p className="nx-muted">{skill.description}</p>

                <dl className="nx-kv">
                  <div><dt>Provenance</dt><dd>{skill.provenance || 'Nexus Core'}</dd></div>
                  <div><dt>Verification Method</dt><dd>{skill.verification_method || 'Sandbox test'}</dd></div>
                  <div><dt>Preconditions</dt><dd className="nx-mono">{preconditions.join(', ') || 'None'}</dd></div>
                  <div><dt>Permissions</dt><dd className="nx-mono">{permissions.join(', ') || 'read_only'}</dd></div>
                </dl>

                <div className="nx-split-2">
                  <div className="nx-code-box">
                    <div className="nx-code-head"><span>Input Contract</span></div>
                    <pre>{JSON.stringify(inputContract, null, 2)}</pre>
                  </div>
                  <div className="nx-code-box">
                    <div className="nx-code-head"><span>Output Contract</span></div>
                    <pre>{JSON.stringify(outputContract, null, 2)}</pre>
                  </div>
                </div>

                {limitations.length > 0 && (
                  <small className="nx-faint">Limitations: {limitations.join(' · ')}</small>
                )}

                <div className="nx-section-head">
                  <small className="nx-mono nx-faint">
                    History runs: {history.length} · Updated {formatTime(skill.updated_at)}
                  </small>
                  {Boolean(skill.recommended_to_corp) && (
                    <span className="nx-pill nx-pill-emerald">
                      <CheckCircle2 size={12} /> Corp Recommended
                    </span>
                  )}
                </div>
              </article>
            )
          })}
        </div>
      ) : (
        <section className="nx-card">
          <EmptyState
            icon={Wrench}
            title="No skills in this category"
            description="Seeded engineering skills will load from the backend skill factory."
          />
        </section>
      )}
    </div>
  )
}
