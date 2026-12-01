import { useCallback, useEffect, useMemo, useState } from 'react'
import { Bot, GitBranch, MessageSquare, RefreshCw, Scale } from 'lucide-react'
import { api, asArray, formatTime, getError, parseJsonField } from '../api'
import { EmptyState, NoticeBanner, PageHeader, StatusPill } from '../components/UiPrimitives'
import type {
  AgentDisagreement,
  Connection,
  CouncilDecision,
  CouncilMessage,
  MissionDetail,
  MissionEdge,
  MissionNode,
  MissionSummary,
  NexusAgent,
} from '../types'

interface PositionedNode {
  node: MissionNode
  x: number
  y: number
  layer: number
}

export function layoutDagNodes(nodes: MissionNode[], edges: MissionEdge[]): PositionedNode[] {
  if (!nodes.length) return []
  const byId = new Map(nodes.map(n => [n.id, n]))
  const incoming = new Map<string, string[]>()
  nodes.forEach(n => incoming.set(n.id, []))
  edges.forEach(e => {
    if (byId.has(e.from_node_id) && byId.has(e.to_node_id)) {
      incoming.get(e.to_node_id)?.push(e.from_node_id)
    }
  })

  const memo = new Map<string, number>()
  const visiting = new Set<string>()
  const depthOf = (id: string): number => {
    if (memo.has(id)) return memo.get(id)!
    if (visiting.has(id)) return 0
    visiting.add(id)
    const parents = incoming.get(id) ?? []
    const d = parents.length ? Math.max(...parents.map(p => depthOf(p) + 1)) : 0
    visiting.delete(id)
    memo.set(id, d)
    return d
  }

  const layers = new Map<number, MissionNode[]>()
  nodes.forEach(n => {
    const l = depthOf(n.id)
    const bucket = layers.get(l) ?? []
    bucket.push(n)
    layers.set(l, bucket)
  })

  const positioned: PositionedNode[] = []
  const sortedLayers = Array.from(layers.keys()).sort((a, b) => a - b)
  sortedLayers.forEach(layerIdx => {
    const row = layers.get(layerIdx) ?? []
    row.forEach((node, rowIdx) => {
      positioned.push({
        node,
        layer: layerIdx,
        x: 40 + layerIdx * 230,
        y: 30 + rowIdx * 96,
      })
    })
  })
  return positioned
}

export function IntelligenceCouncilPage({ connection }: { connection: Connection }) {
  const [agents, setAgents] = useState<NexusAgent[]>([])
  const [missions, setMissions] = useState<MissionSummary[]>([])
  const [selectedMissionId, setSelectedMissionId] = useState('')
  const [missionDetail, setMissionDetail] = useState<MissionDetail | null>(null)
  const [messages, setMessages] = useState<CouncilMessage[]>([])
  const [disagreements, setDisagreements] = useState<AgentDisagreement[]>([])
  const [decisions, setDecisions] = useState<CouncilDecision[]>([])
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [aRes, mRes, msgRes, disRes, decRes] = await Promise.all([
        api<unknown>(connection, '/nexus/agents'),
        api<unknown>(connection, '/nexus/missions'),
        api<unknown>(connection, '/nexus/council/messages'),
        api<unknown>(connection, '/nexus/council/disagreements'),
        api<unknown>(connection, '/nexus/council/decisions'),
      ])
      const loadedAgents = asArray<NexusAgent>(aRes, 'agents', 'items')
      const loadedMissions = asArray<MissionSummary>(mRes, 'missions', 'items')
      setAgents(loadedAgents)
      setMissions(loadedMissions)
      setMessages(asArray<CouncilMessage>(msgRes, 'messages', 'items'))
      setDisagreements(asArray<AgentDisagreement>(disRes, 'disagreements', 'items'))
      setDecisions(asArray<CouncilDecision>(decRes, 'decisions', 'items'))
      setSelectedMissionId(prev => prev || loadedMissions[0]?.id || '')
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    if (!selectedMissionId) {
      setMissionDetail(null)
      return
    }
    let active = true
    api<MissionDetail>(connection, `/nexus/missions/${encodeURIComponent(selectedMissionId)}`)
      .then(detail => {
        if (active) setMissionDetail(detail)
      })
      .catch(err => {
        if (active) setError(getError(err))
      })
    return () => {
      active = false
    }
  }, [connection, selectedMissionId])

  const dagNodes = missionDetail?.nodes ?? []
  const dagEdges = missionDetail?.edges ?? []
  const positioned = useMemo(() => layoutDagNodes(dagNodes, dagEdges), [dagNodes, dagEdges])
  const nodePosById = useMemo(
    () => new Map(positioned.map(p => [p.node.id, p])),
    [positioned],
  )
  const svgWidth = Math.max(720, positioned.reduce((m, p) => Math.max(m, p.x + 210), 0))
  const svgHeight = Math.max(240, positioned.reduce((m, p) => Math.max(m, p.y + 92), 0))

  return (
    <div className="nx-page">
      <PageHeader
        title="Intelligence Council"
        subtitle="Persistent 5-agent engineering council: charters, model bindings, delegation DAGs, and adversarial review outcomes."
        actions={
          <button type="button" className="nx-btn" onClick={() => void load()}>
            <RefreshCw size={14} /> Refresh Council
          </button>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}

      <section className="nx-cards-grid">
        {agents.map(agent => {
          const responsibilities = parseJsonField<string[]>(
            agent.responsibilities,
            agent.responsibilities_json,
            [],
          )
          const permissions = parseJsonField<string[]>(
            agent.allowed_permissions,
            agent.allowed_permissions_json,
            [],
          )
          return (
            <article key={agent.id} className="nx-card nx-subcard">
              <div className="nx-section-head">
                <div>
                  <span className="nx-agent-callsign">
                    <Bot size={15} /> {agent.callsign}
                  </span>
                  <h3>{agent.title}</h3>
                </div>
                <StatusPill label={agent.operational_state} />
              </div>
              <p className="nx-muted">{agent.charter || agent.authority || 'Persistent council member'}</p>
              <dl className="nx-kv">
                <div><dt>Agent ID</dt><dd className="nx-mono">{agent.id}</dd></div>
                <div><dt>Tier</dt><dd>{agent.tier}</dd></div>
                <div><dt>Assigned Model</dt><dd className="nx-mono">{agent.assigned_model_id || 'Dynamic Role Routing'}</dd></div>
                <div><dt>Completed / Failed</dt><dd>{agent.tasks_completed} / {agent.tasks_failed}</dd></div>
              </dl>
              {responsibilities.length > 0 && (
                <div className="nx-chip-list">
                  {responsibilities.slice(0, 4).map(item => (
                    <span key={item} className="nx-chip">{item}</span>
                  ))}
                </div>
              )}
              {permissions.length > 0 && (
                <small className="nx-faint nx-mono">Permissions: {permissions.join(', ')}</small>
              )}
            </article>
          )
        })}
      </section>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Delegation DAG Visualization</h2>
            <p>Real mission task graph nodes, dependency edges, and bounded ARGUS revision state</p>
          </div>
          {missions.length > 0 && (
            <select
              aria-label="Select mission DAG"
              value={selectedMissionId}
              onChange={e => setSelectedMissionId(e.target.value)}
            >
              {missions.map(m => (
                <option key={m.id} value={m.id}>
                  {m.title} ({m.status})
                </option>
              ))}
            </select>
          )}
        </div>
        {positioned.length ? (
          <div className="nx-dag-scroll">
            <svg width={svgWidth} height={svgHeight} className="nx-dag-svg" role="img" aria-label="Mission Delegation DAG">
              <defs>
                <marker id="nx-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
                  <path d="M0,0 L8,4 L0,8 Z" fill="#6366f1" />
                </marker>
              </defs>
              {dagEdges.map(edge => {
                const from = nodePosById.get(edge.from_node_id)
                const to = nodePosById.get(edge.to_node_id)
                if (!from || !to) return null
                const x1 = from.x + 190
                const y1 = from.y + 34
                const x2 = to.x
                const y2 = to.y + 34
                const cx = (x1 + x2) / 2
                return (
                  <g key={edge.id}>
                    <path
                      d={`M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`}
                      fill="none"
                      stroke="rgba(99, 102, 241, 0.55)"
                      strokeWidth={1.8}
                      markerEnd="url(#nx-arrow)"
                    />
                  </g>
                )
              })}
              {positioned.map(({ node, x, y }) => {
                const status = node.status.toUpperCase()
                const stroke =
                  status === 'COMPLETED' || status === 'APPROVED'
                    ? '#10b981'
                    : status === 'FAILED' || status === 'REVISION_REQUIRED'
                      ? '#f43f5e'
                      : status === 'RUNNING' || status === 'IN_REVIEW'
                        ? '#22d3ee'
                        : '#6366f1'
                return (
                  <g key={node.id} transform={`translate(${x}, ${y})`}>
                    <rect width={190} height={68} rx={10} fill="#141932" stroke={stroke} strokeWidth={1.5} />
                    <text x={12} y={20} fill="#f1f5f9" fontSize="11" fontWeight="650">
                      {(node.agent_id || node.node_key).replace('agent_', '').toUpperCase()}
                    </text>
                    <text x={12} y={37} fill="#cbd5e1" fontSize="11">
                      {node.title.slice(0, 24)}
                    </text>
                    <text x={12} y={55} fill="#94a3b8" fontSize="10">
                      {node.status} · rev {node.revision_count}/{node.max_revisions}
                    </text>
                  </g>
                )
              })}
            </svg>
          </div>
        ) : (
          <EmptyState
            icon={GitBranch}
            title="No DAG nodes to render"
            description="Launch a mission from the Command Centre to inspect the ATHENA → PROMETHEUS → HEPHAESTUS → ARGUS → MNEMOS delegation graph."
          />
        )}
      </section>

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Structured Council Messages</h2>
              <p>Evidence-backed inter-agent protocol messages</p>
            </div>
            <MessageSquare size={16} />
          </div>
          {messages.length ? (
            <div className="nx-stream">
              {messages.slice(0, 30).map(msg => (
                <article key={msg.id} className="nx-stream-item">
                  <div className="nx-stream-meta">
                    <strong className="nx-mono">
                      {msg.sender_id} → {msg.recipient_id}
                    </strong>
                    <StatusPill label={msg.msg_type} />
                    <time>{formatTime(msg.created_at)}</time>
                  </div>
                  <p>{msg.summary}</p>
                </article>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={MessageSquare}
              title="No council messages recorded"
              description="Structured agent protocol messages appear here during mission execution."
            />
          )}
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Disagreements & Review Outcomes</h2>
              <p>ARGUS challenges, bounded revisions, and ATHENA arbitration</p>
            </div>
            <Scale size={16} />
          </div>
          {disagreements.length || decisions.length ? (
            <div className="nx-stream">
              {disagreements.map(item => (
                <article key={item.id} className="nx-stream-item">
                  <div className="nx-stream-meta">
                    <strong className="nx-mono">
                      {item.challenger_agent_id} challenged {item.target_agent_id}
                    </strong>
                    <StatusPill label={item.resolution_status} />
                  </div>
                  <p>{item.claim_disputed}</p>
                  {item.resolution_summary && <small className="nx-muted">Resolution: {item.resolution_summary}</small>}
                </article>
              ))}
              {decisions.map(dec => (
                <article key={dec.id} className="nx-stream-item">
                  <div className="nx-stream-meta">
                    <strong>{dec.title}</strong>
                    <StatusPill label={dec.requires_founder_approval ? 'AWAITING_APPROVAL' : 'DECIDED'} />
                  </div>
                  <p>{dec.selected_option || dec.rationale}</p>
                  {dec.dissent_summary && <small className="nx-faint">Dissent: {dec.dissent_summary}</small>}
                </article>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={Scale}
              title="No disagreements or decisions yet"
              description="Adversarial challenges from ARGUS and council synthesis records appear here."
            />
          )}
        </section>
      </div>
    </div>
  )
}
