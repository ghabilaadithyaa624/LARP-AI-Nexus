import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Save, Settings2 } from 'lucide-react'
import { api, getError, json } from '../api'
import { NoticeBanner, PageHeader } from '../components/UiPrimitives'
import { OPERATING_MODES } from '../types'
import type {
  BridgeDiscovery,
  BridgeStatusResponse,
  Connection,
  NexusSettings,
  OperatingMode,
  OperationsSnapshot,
} from '../types'

export function SettingsPage({
  connection,
  settings,
  onSettingsUpdated,
}: {
  connection: Connection
  settings: NexusSettings | null
  onSettingsUpdated: (next: NexusSettings) => void
}) {
  const [defaultMode, setDefaultMode] = useState<OperatingMode>('SUPERVISED')
  const [monitorInterval, setMonitorInterval] = useState(30)
  const [tokenBudget, setTokenBudget] = useState(60000)
  const [ollamaPort, setOllamaPort] = useState(11434)
  const [localPort, setLocalPort] = useState(1234)
  const [ollamaCpu, setOllamaCpu] = useState(false)
  const [embeddingModel, setEmbeddingModel] = useState('')
  const [ramWarning, setRamWarning] = useState(85)
  const [vramWarning, setVramWarning] = useState(90)
  const [externalNetwork, setExternalNetwork] = useState(false)
  const [allowExperimental, setAllowExperimental] = useState(false)
  const [cooperativeLease, setCooperativeLease] = useState(true)
  const [corpRepoDir, setCorpRepoDir] = useState('')
  const [corpDataDir, setCorpDataDir] = useState('')
  const [bridgeDiscovery, setBridgeDiscovery] = useState<BridgeDiscovery>({})

  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const loadContext = useCallback(async () => {
    try {
      const [opRes, bridgeRes] = await Promise.all([
        api<OperationsSnapshot>(connection, '/nexus/operations'),
        api<BridgeStatusResponse>(connection, '/nexus/bridge/status'),
      ])
      const opState = opRes.operating_state ?? opRes.state
      if (opState?.mode) setDefaultMode(opState.mode)
      if (opState?.monitor_interval_sec != null) setMonitorInterval(opState.monitor_interval_sec)
      if (opState?.default_token_budget != null) setTokenBudget(opState.default_token_budget)
      const disc = bridgeRes.discovery ?? bridgeRes.status ?? {}
      setBridgeDiscovery(disc)
      setCorpRepoDir(prev => prev || String(disc.repo_path ?? ''))
      setCorpDataDir(prev => prev || String(disc.data_dir ?? ''))
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void loadContext()
  }, [loadContext])

  useEffect(() => {
    if (!settings) return
    setMonitorInterval(settings.monitor_interval_sec ?? 30)
    setTokenBudget(settings.default_token_budget ?? 60000)
    setOllamaPort(settings.ollama_port ?? 11434)
    setLocalPort(settings.local_port ?? 1234)
    setOllamaCpu(Boolean(settings.ollama_cpu))
    setEmbeddingModel(settings.embedding_model ?? '')
    setRamWarning(settings.ram_warning ?? 85)
    setVramWarning(settings.vram_warning ?? 90)
    setExternalNetwork(Boolean(settings.external_network))
    setAllowExperimental(Boolean(settings.allow_experimental_models))
    setCooperativeLease(settings.cooperative_lease_enabled !== false)
    if (settings.corp_repo_dir) setCorpRepoDir(String(settings.corp_repo_dir))
    if (settings.corp_data_dir) setCorpDataDir(String(settings.corp_data_dir))
  }, [settings])

  async function handleSave(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setNotice('')
    setError('')
    try {
      const updated = await api<NexusSettings>(
        connection,
        '/settings',
        json('PATCH', {
          monitor_interval_sec: Math.max(5, Math.min(3600, Number(monitorInterval) || 30)),
          default_token_budget: Math.max(4096, Math.min(500000, Number(tokenBudget) || 60000)),
          ollama_port: Number(ollamaPort) || 11434,
          local_port: Number(localPort) || 1234,
          ollama_cpu: ollamaCpu,
          embedding_model: embeddingModel.trim(),
          ram_warning: Math.max(50, Math.min(99, Number(ramWarning) || 85)),
          vram_warning: Math.max(50, Math.min(99, Number(vramWarning) || 90)),
          external_network: externalNetwork,
          allow_experimental_models: allowExperimental,
          cooperative_lease_enabled: cooperativeLease,
        }),
      )
      await api(connection, '/nexus/operations/mode', json('POST', { mode: defaultMode }))
      onSettingsUpdated(updated)
      setNotice('Nexus settings and default operating mode saved.')
    } catch (err) {
      setError(getError(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="nx-page">
      <PageHeader
        title="Settings"
        subtitle="Configure Nexus operating defaults, monitor intervals, token budgets, Ollama loopback parameters, and read-only Corporation paths."
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}
      {notice && <NoticeBanner tone="emerald" message={notice} onDismiss={() => setNotice('')} />}

      <form className="nx-card nx-settings-form" onSubmit={handleSave}>
        <div className="nx-section-head">
          <div>
            <h2>Autonomous Operations & Inference</h2>
            <p>Persisted locally in %LOCALAPPDATA%\LARP\LARP AI Nexus\nexus.sqlite3</p>
          </div>
          <Settings2 size={16} />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Operating Mode Default</strong>
            <small>Default orchestration mode for missions and monitor daemon</small>
          </div>
          <select value={defaultMode} onChange={e => setDefaultMode(e.target.value as OperatingMode)}>
            {OPERATING_MODES.map(m => <option key={m} value={m}>{m}</option>)}
          </select>
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Monitor Interval (seconds)</strong>
            <small>Minimum 5 seconds between passive daemon health ticks</small>
          </div>
          <input
            type="number"
            min={5}
            max={3600}
            value={monitorInterval}
            onChange={e => setMonitorInterval(Number(e.target.value))}
          />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Default Token Budget</strong>
            <small>Per-mission ceiling enforced across all 5 council agents (4,096–500,000)</small>
          </div>
          <input
            type="number"
            min={4096}
            max={500000}
            step={1000}
            value={tokenBudget}
            onChange={e => setTokenBudget(Number(e.target.value))}
          />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Ollama Loopback Port</strong>
            <small>Default local Ollama server port (11434)</small>
          </div>
          <input
            type="number"
            min={1}
            max={65535}
            value={ollamaPort}
            onChange={e => setOllamaPort(Number(e.target.value))}
          />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Local Compatible Port</strong>
            <small>Loopback OpenAI-compatible adapter port (e.g. llama.cpp / LM Studio)</small>
          </div>
          <input
            type="number"
            min={1}
            max={65535}
            value={localPort}
            onChange={e => setLocalPort(Number(e.target.value))}
          />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>CPU-Only Ollama Inference</strong>
            <small>Force CPU placement when RTX 3050 VRAM is reserved by LARP AI Corporation</small>
          </div>
          <input type="checkbox" checked={ollamaCpu} onChange={e => setOllamaCpu(e.target.checked)} />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Embedding Model</strong>
            <small>Local Ollama embedding model used for hybrid Organizational Brain semantic retrieval</small>
          </div>
          <input
            type="text"
            value={embeddingModel}
            onChange={e => setEmbeddingModel(e.target.value)}
            placeholder="e.g., nomic-embed-text or all-minilm:22m"
          />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Cooperative Compute Lease</strong>
            <small>Share .compute_lease.json with LARP AI Corporation before heavy GPU inference</small>
          </div>
          <input type="checkbox" checked={cooperativeLease} onChange={e => setCooperativeLease(e.target.checked)} />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>External Network / Colab Gate</strong>
            <small>Enable only when explicitly authorizing remote Colab training jobs</small>
          </div>
          <input type="checkbox" checked={externalNetwork} onChange={e => setExternalNetwork(e.target.checked)} />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Allow Experimental Models</strong>
            <small>Allow non-commercial/experimental models in non-commercial research benchmarks</small>
          </div>
          <input type="checkbox" checked={allowExperimental} onChange={e => setAllowExperimental(e.target.checked)} />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>RAM / VRAM Warning Thresholds (%)</strong>
            <small>Alert thresholds displayed in live telemetry</small>
          </div>
          <div className="nx-action-row">
            <input type="number" min={50} max={99} value={ramWarning} onChange={e => setRamWarning(Number(e.target.value))} aria-label="RAM warning percent" />
            <input type="number" min={50} max={99} value={vramWarning} onChange={e => setVramWarning(Number(e.target.value))} aria-label="VRAM warning percent" />
          </div>
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Corporation Repository Path (Read-Only)</strong>
            <small>Inspected read-only by Corporation Bridge (override via NEXUS_CORP_REPO_DIR)</small>
          </div>
          <input
            type="text"
            readOnly
            className="nx-mono nx-wide-input"
            value={corpRepoDir || String(bridgeDiscovery.repo_path || '~/Downloads/LARP-AI-OS')}
          />
        </div>

        <div className="nx-field-row">
          <div>
            <strong>Corporation Data Directory (Read-Only)</strong>
            <small>Contains workspace.sqlite3 via mode=ro URI (override via NEXUS_CORP_DATA_DIR)</small>
          </div>
          <input
            type="text"
            readOnly
            className="nx-mono nx-wide-input"
            value={corpDataDir || String(bridgeDiscovery.data_dir || '%LOCALAPPDATA%\\LARP\\LARP AI OS')}
          />
        </div>

        <div className="nx-mt">
          <button type="submit" className="nx-btn nx-btn-primary" disabled={saving}>
            <Save size={14} /> {saving ? 'Saving…' : 'Save Settings'}
          </button>
        </div>
      </form>
    </div>
  )
}
