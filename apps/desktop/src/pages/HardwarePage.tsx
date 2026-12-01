import { useCallback, useEffect, useState } from 'react'
import { Activity, Cpu, HardDrive, MemoryStick, Microchip, RefreshCw, ShieldAlert } from 'lucide-react'
import { api, formatBytes, formatPct, formatTime, getError } from '../api'
import { EmptyState, MetricCard, NoticeBanner, PageHeader, StatusPill, TelemetryPlot } from '../components/UiPrimitives'
import type { Connection, GovernorSnapshot, Hardware, TelemetrySample } from '../types'

export function HardwarePage({
  connection,
  hardware,
  samples,
  live,
}: {
  connection: Connection
  hardware: Hardware | null
  samples: TelemetrySample[]
  live: boolean
}) {
  const [governor, setGovernor] = useState<GovernorSnapshot | null>(null)
  const [hidden, setHidden] = useState<string[]>([])
  const [error, setError] = useState('')

  const loadGovernor = useCallback(async () => {
    try {
      const resp = await api<GovernorSnapshot>(connection, '/nexus/governor')
      setGovernor(resp)
      setError('')
    } catch (err) {
      setError(getError(err))
    }
  }, [connection])

  useEffect(() => {
    void loadGovernor()
    const timer = setInterval(() => {
      void loadGovernor()
    }, 5000)
    return () => clearInterval(timer)
  }, [loadGovernor])

  const gpu = hardware?.gpus?.[0]
  const vramPct =
    gpu?.total_bytes && gpu.used_bytes != null && gpu.total_bytes > 0
      ? Math.round((gpu.used_bytes / gpu.total_bytes) * 100)
      : null

  const series = [
    { id: 'CPU', color: '#22d3ee', data: samples.map(s => s.cpu) },
    { id: 'RAM', color: '#8b5cf6', data: samples.map(s => s.ram) },
    { id: 'GPU', color: '#6366f1', data: samples.map(s => s.gpu) },
    { id: 'VRAM', color: '#10b981', data: samples.map(s => s.vram) },
  ]
  const visible = series.filter(item => !hidden.includes(item.id))

  const ext = governor?.external_inference
  const processes = hardware?.processes

  return (
    <div className="nx-page">
      <PageHeader
        title="Hardware Monitor"
        subtitle="Real-time WebSocket CPU, RAM, disk, RTX 3050 VRAM metrics, Shared Compute Governor leases, and external Corporation detection."
        badge={<StatusPill label={live ? 'TELEMETRY LIVE' : 'CONNECTING'} tone={live ? 'emerald' : 'amber'} />}
        actions={
          <button type="button" className="nx-btn" onClick={() => void loadGovernor()}>
            <RefreshCw size={14} /> Refresh Governor
          </button>
        }
      />

      {error && <NoticeBanner tone="rose" message={error} onDismiss={() => setError('')} />}

      <div className="nx-metrics-4">
        <MetricCard
          label="CPU Utilization"
          value={formatPct(hardware?.cpu?.percent)}
          hint={hardware ? `${hardware.cpu.logical_cores ?? '—'} logical cores` : 'Waiting for WebSocket'}
          icon={Cpu}
          accent="cyan"
          spark={<TelemetryPlot data={[samples.map(s => s.cpu)]} colors={['#22d3ee']} height={28} />}
        />
        <MetricCard
          label="System RAM"
          value={formatPct(hardware?.ram?.percent)}
          hint={hardware ? `${formatBytes(hardware.ram.used_bytes)} / ${formatBytes(hardware.ram.total_bytes)}` : 'Waiting'}
          icon={MemoryStick}
          accent="purple"
          spark={<TelemetryPlot data={[samples.map(s => s.ram)]} colors={['#8b5cf6']} height={28} />}
        />
        <MetricCard
          label="RTX 3050 / GPU"
          value={gpu ? `${formatPct(gpu.percent)} / ${vramPct != null ? `${vramPct}% VRAM` : '—'}` : '—'}
          hint={gpu ? `${gpu.name} · ${formatBytes(gpu.used_bytes)} / ${formatBytes(gpu.total_bytes)}` : 'No NVIDIA GPU detected'}
          icon={Microchip}
          accent="indigo"
          spark={<TelemetryPlot data={[samples.map(s => s.vram ?? s.gpu)]} colors={['#10b981']} height={28} />}
        />
        <MetricCard
          label="Disk Utilization"
          value={formatPct(hardware?.disk?.percent)}
          hint={hardware ? `${formatBytes(hardware.disk.used_bytes)} / ${formatBytes(hardware.disk.total_bytes)}` : 'Waiting'}
          icon={HardDrive}
          accent="amber"
          spark={<TelemetryPlot data={[samples.map(s => s.disk)]} colors={['#f59e0b']} height={28} />}
        />
      </div>

      <div className="nx-split-2">
        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Live Resource Timeline (Last 2 Minutes)</h2>
              <p>Streaming via WebSocket /api/telemetry</p>
            </div>
            <Activity size={16} />
          </div>
          <div className="nx-plot-body">
            <div className="nx-axis" aria-hidden="true">
              {[100, 75, 50, 25, 0].map(v => <span key={v}>{v}%</span>)}
            </div>
            <div className="nx-plot-fill">
              <TelemetryPlot
                data={visible.map(s => s.data)}
                colors={visible.map(s => s.color)}
                height={156}
                grid
              />
              <div className="nx-x-axis">
                <span>−2 min</span>
                <span>−60 s</span>
                <span>Now</span>
              </div>
            </div>
          </div>
          <div className="nx-legend">
            {series.map(item => (
              <button
                key={item.id}
                type="button"
                aria-pressed={!hidden.includes(item.id)}
                onClick={() =>
                  setHidden(prev => (prev.includes(item.id) ? prev.filter(id => id !== item.id) : [...prev, item.id]))
                }
              >
                <i style={{ background: item.color }} /> {item.id}
              </button>
            ))}
          </div>
        </section>

        <section className="nx-card">
          <div className="nx-section-head">
            <div>
              <h2>Shared Compute Governor & Cooperative Lease</h2>
              <p>Prevents VRAM contention between LARP AI Nexus and LARP AI Corporation</p>
            </div>
            <ShieldAlert size={16} />
          </div>
          <dl className="nx-kv">
            <div>
              <dt>Emergency Stop</dt>
              <dd><StatusPill label={governor?.emergency_stop ? 'ENGAGED' : 'CLEAR'} tone={governor?.emergency_stop ? 'rose' : 'emerald'} /></dd>
            </div>
            <div>
              <dt>External Corp Inference Detected</dt>
              <dd>
                <StatusPill
                  label={ext?.external_active || processes?.larp_backend_active ? 'EXTERNAL ACTIVE' : 'IDLE'}
                  tone={ext?.external_active || processes?.larp_backend_active ? 'amber' : 'emerald'}
                />
              </dd>
            </div>
            <div><dt>Active Cooperative Lease</dt><dd className="nx-mono">{governor?.active_lease ? `${governor.active_lease.holder_app} (${governor.active_lease.model_name})` : 'No active lease'}</dd></div>
            <div><dt>Lease File</dt><dd className="nx-mono">{governor?.lease_file_path || '%LOCALAPPDATA%\\LARP\\.compute_lease.json'}</dd></div>
            <div><dt>Resident Ollama Models</dt><dd className="nx-mono">{governor?.resident_models?.join(', ') || 'None loaded'}</dd></div>
            <div><dt>Corp Backend / Ollama RSS</dt><dd className="nx-mono">{processes ? `${processes.larp_backend_rss_mb} MB / ${processes.ollama_rss_mb} MB` : '—'}</dd></div>
          </dl>
        </section>
      </div>

      <section className="nx-card">
        <div className="nx-section-head">
          <div>
            <h2>Detected AI Compute Processes & GPU Telemetry</h2>
            <p>Live process inspection across Nexus, Corporation (larp-backend), and Ollama runners</p>
          </div>
        </div>
        {processes?.items?.length ? (
          <div className="nx-table-wrap">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>PID</th>
                  <th>Process</th>
                  <th>Role</th>
                  <th>RSS Memory</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {processes.items.map(proc => (
                  <tr key={proc.pid}>
                    <td className="nx-mono">{proc.pid}</td>
                    <td className="nx-mono"><strong>{proc.name}</strong></td>
                    <td><StatusPill label={proc.role} /></td>
                    <td className="nx-mono">{proc.rss_mb} MB</td>
                    <td><StatusPill label={proc.status || 'running'} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            icon={Cpu}
            title="No external AI compute processes active"
            description="Running Ollama runners or Corporation backends will appear here in real time."
          />
        )}
        {hardware?.gpus?.length ? (
          <div className="nx-subcard nx-mt">
            {hardware.gpus.map((g, i) => (
              <dl key={i} className="nx-kv">
                <div><dt>GPU Device</dt><dd>{g.name}</dd></div>
                <div><dt>Driver</dt><dd className="nx-mono">{g.driver}</dd></div>
                <div><dt>Temperature</dt><dd>{g.temperature_c != null ? `${g.temperature_c} °C` : '—'}</dd></div>
                <div><dt>VRAM Used / Total</dt><dd className="nx-mono">{formatBytes(g.used_bytes)} / {formatBytes(g.total_bytes)}</dd></div>
              </dl>
            ))}
          </div>
        ) : null}
        {governor?.leases?.length ? (
          <div className="nx-table-wrap nx-mt">
            <table className="nx-table">
              <thead>
                <tr>
                  <th>Lease Holder</th>
                  <th>Model</th>
                  <th>Status</th>
                  <th>VRAM Reserved</th>
                  <th>Expires</th>
                </tr>
              </thead>
              <tbody>
                {governor.leases.map(l => (
                  <tr key={l.id}>
                    <td className="nx-mono">{l.holder_app} (pid {l.holder_pid})</td>
                    <td className="nx-mono">{l.model_name || l.workload_kind}</td>
                    <td><StatusPill label={l.status} /></td>
                    <td className="nx-mono">{l.vram_reserved_mb} MB</td>
                    <td className="nx-mono">{formatTime(l.expires_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>
    </div>
  )
}
