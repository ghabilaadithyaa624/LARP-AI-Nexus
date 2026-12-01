import { describe, expect, it, vi } from 'vitest'
import {
  apiFetch,
  appendTelemetrySample,
  asArray,
  formatBytes,
  json,
  parseJsonField,
  statusTone,
} from '../api'
import { ALL_PAGES, NAV_SECTIONS } from '../navigation'
import { layoutDagNodes } from './IntelligenceCouncilPage'
import {
  BRAIN_FOLDERS,
  FAILURE_TAXONOMY_CLASSES,
  NEXUS_AGENT_IDS,
  OPERATING_MODES,
  PROPOSAL_PIPELINE_STAGES,
} from '../types'
import type { Hardware, MissionEdge, MissionNode, TelemetrySample } from '../types'

describe('LARP AI Nexus navigation & domain contracts', () => {
  it('registers all 14 required laboratory pages with unique ids', () => {
    expect(ALL_PAGES).toHaveLength(14)
    const ids = ALL_PAGES.map(page => page.id)
    expect(new Set(ids).size).toBe(14)
    expect(NAV_SECTIONS.length).toBe(4)

    const byId = Object.fromEntries(ALL_PAGES.map(p => [p.id, p]))
    expect(byId.command?.label).toBe('Command Centre')
    expect(byId.council?.label).toBe('Intelligence Council')
    expect(byId.bridge?.label).toBe('Corporation Connection')
    expect(byId.research?.label).toBe('Research Laboratory')
    expect(byId.arena?.label).toBe('Model Arena')
    expect(byId.failures?.label).toBe('Failure Intelligence')
    expect(byId.skills?.label).toBe('Engineering Skill Factory')
    expect(byId.brain?.label).toBe('Organizational Brain')
    expect(byId.training?.label).toBe('Training Laboratory')
    expect(byId.proposals?.label).toBe('Improvement Proposals')
    expect(byId.operations?.label).toBe('Live Operations')
    expect(byId.security?.label).toBe('Approvals & Security')
    expect(byId.hardware?.label).toBe('Hardware Monitor')
    expect(byId.settings?.label).toBe('Settings')
  })

  it('matches exact Nexus constants from INTERFACE_CONTRACT.md', () => {
    expect(NEXUS_AGENT_IDS).toEqual([
      'agent_athena',
      'agent_prometheus',
      'agent_hephaestus',
      'agent_argus',
      'agent_mnemos',
    ])
    expect(FAILURE_TAXONOMY_CLASSES).toHaveLength(14)
    expect(FAILURE_TAXONOMY_CLASSES).toContain('MODEL_CAPABILITY_FAILURE')
    expect(FAILURE_TAXONOMY_CLASSES).toContain('KNOWLEDGE_RETRIEVAL_FAILURE')
    expect(BRAIN_FOLDERS).toHaveLength(11)
    expect(BRAIN_FOLDERS).toContain('00_Intelligence_Council')
    expect(BRAIN_FOLDERS).toContain('_system')
    expect(OPERATING_MODES).toEqual(['MANUAL', 'SUPERVISED', 'RESEARCH', 'MONITOR', 'IMPROVEMENT'])
    expect(PROPOSAL_PIPELINE_STAGES).toHaveLength(12)
  })
})

describe('API client & telemetry helpers', () => {
  it('maintains bounded 60-sample telemetry buffer and computes VRAM %', () => {
    let samples: TelemetrySample[] = []
    for (let i = 0; i < 65; i++) {
      const hw: Hardware = {
        timestamp: `2026-11-30T12:00:${String(i).padStart(2, '0')}Z`,
        platform: 'Windows 11',
        architecture: 'AMD64',
        uptime_seconds: i,
        cpu: { percent: 25, logical_cores: 12 },
        ram: { percent: 48, used_bytes: 8 * 1024 ** 3, total_bytes: 16 * 1024 ** 3 },
        disk: { percent: 55, used_bytes: 200 * 1024 ** 3, total_bytes: 400 * 1024 ** 3 },
        gpus: [
          {
            name: 'NVIDIA GeForce RTX 3050',
            driver: '560.0',
            percent: 40,
            used_bytes: 2 * 1024 ** 3,
            total_bytes: 6 * 1024 ** 3,
            temperature_c: 52,
          },
        ],
      }
      samples = appendTelemetrySample(samples, hw)
    }
    expect(samples).toHaveLength(60)
    expect(samples.at(-1)?.vram).toBe(33.3)
    // Duplicate timestamp should be ignored
    const dup = appendTelemetrySample(samples, {
      timestamp: samples.at(-1)!.timestamp,
      platform: 'Windows 11',
      architecture: 'AMD64',
      uptime_seconds: 99,
      cpu: { percent: 99, logical_cores: 12 },
      ram: { percent: 99, used_bytes: 1, total_bytes: 1 },
      disk: { percent: 99, used_bytes: 1, total_bytes: 1 },
      gpus: [],
    })
    expect(dup).toBe(samples)
  })

  it('normalizes array envelopes, JSON fallback fields, bytes, and status tones', () => {
    expect(asArray([{ id: 1 }])).toEqual([{ id: 1 }])
    expect(asArray({ agents: [{ id: 'a' }] }, 'agents')).toEqual([{ id: 'a' }])
    expect(asArray({ items: [{ id: 'x' }] }, 'missing')).toEqual([{ id: 'x' }])
    expect(asArray(null)).toEqual([])

    expect(parseJsonField(undefined, '["a","b"]', [])).toEqual(['a', 'b'])
    expect(parseJsonField(['direct'], '["ignored"]', [])).toEqual(['direct'])
    expect(parseJsonField(undefined, '{bad-json', ['fallback'])).toEqual(['fallback'])

    expect(formatBytes(2 * 1024 ** 3)).toBe('2.00 GB')
    expect(formatBytes(null)).toBe('—')

    expect(statusTone('VERIFIED')).toBe('emerald')
    expect(statusTone('PENDING_APPROVAL')).toBe('amber')
    expect(statusTone('FAILED')).toBe('rose')
    expect(statusTone('RUNNING')).toBe('cyan')
  })

  it('attaches Bearer token and surfaces FastAPI detail errors cleanly', async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Policy denied' }), {
        status: 403,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', mockFetch)
    try {
      await expect(
        apiFetch(
          { base_url: 'http://127.0.0.1:49999', token: 'a'.repeat(32) },
          '/nexus/proposals',
          json('POST', { title: 'Test' }),
        ),
      ).rejects.toThrow('Policy denied')
      const [url, init] = mockFetch.mock.calls[0] as [string, RequestInit]
      expect(url).toBe('http://127.0.0.1:49999/api/nexus/proposals')
      expect((init.headers as Headers).get('Authorization')).toBe(`Bearer ${'a'.repeat(32)}`)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

describe('Delegation DAG layout helper', () => {
  it('assigns monotonic topological layers along dependency edges', () => {
    const mkNode = (id: string, agent: string): MissionNode => ({
      id,
      mission_id: 'm1',
      node_key: id,
      title: id,
      description: '',
      agent_id: agent,
      task_type: 'analysis',
      status: 'COMPLETED',
      revision_count: 0,
      max_revisions: 2,
      output_summary: '',
      assigned_model_id: '',
      tokens_used: 0,
      error_detail: '',
    })
    const nodes = [
      mkNode('n1', 'agent_athena'),
      mkNode('n2', 'agent_prometheus'),
      mkNode('n3', 'agent_argus'),
    ]
    const edges: MissionEdge[] = [
      { id: 'e1', mission_id: 'm1', from_node_id: 'n1', to_node_id: 'n2', edge_type: 'depends_on' },
      { id: 'e2', mission_id: 'm1', from_node_id: 'n2', to_node_id: 'n3', edge_type: 'depends_on' },
    ]
    const positioned = layoutDagNodes(nodes, edges)
    const layers = Object.fromEntries(positioned.map(p => [p.node.id, p.layer]))
    expect(layers).toEqual({ n1: 0, n2: 1, n3: 2 })
    expect(positioned[2].x).toBeGreaterThan(positioned[1].x)
    expect(positioned[1].x).toBeGreaterThan(positioned[0].x)
  })
})
