import { invoke, isTauri } from '@tauri-apps/api/core'
import type { Connection, Hardware, TelemetrySample } from './types'

export async function openConnection(): Promise<Connection> {
  if (isTauri()) {
    return invoke<Connection>('backend_connection')
  }
  const base_url = import.meta.env.DEV ? import.meta.env.VITE_NEXUS_API_URL : undefined
  const token = import.meta.env.DEV ? import.meta.env.VITE_NEXUS_DEV_TOKEN : undefined
  if (!base_url || !token) {
    throw new Error('Start the local browser workspace with scripts/Start-Windows.ps1 -Browser (or set VITE_NEXUS_API_URL and VITE_NEXUS_DEV_TOKEN).')
  }
  return { base_url, token }
}

export function getError(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export async function apiFetch(
  connection: Connection,
  path: string,
  options?: RequestInit & { timeoutMs?: number },
): Promise<Response> {
  const headers = new Headers(options?.headers)
  headers.set('Authorization', `Bearer ${connection.token}`)
  const timeoutMs = options?.timeoutMs ?? 25000
  const signal =
    options?.signal ?? (timeoutMs > 0 ? AbortSignal.timeout(timeoutMs) : undefined)
  const response = await fetch(`${connection.base_url}/api${path}`, {
    ...options,
    headers,
    signal,
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail =
      body && typeof body.detail === 'string'
        ? body.detail
        : body && typeof body.message === 'string'
          ? body.message
          : `The local Nexus service returned HTTP ${response.status}.`
    throw new Error(detail)
  }
  return response
}

export async function api<T>(
  connection: Connection,
  path: string,
  options?: RequestInit & { timeoutMs?: number },
): Promise<T> {
  const res = await apiFetch(connection, path, options)
  return res.json() as Promise<T>
}

export function json(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

export function connectTelemetry(
  connection: Connection,
  onHardware: (hardware: Hardware) => void,
  onLiveChange: (live: boolean) => void,
): () => void {
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let socket: WebSocket | undefined

  const connect = () => {
    const wsUrl = connection.base_url.replace(/^http/, 'ws') + '/api/telemetry'
    socket = new WebSocket(wsUrl)
    socket.onopen = () => {
      socket?.send(`Bearer ${connection.token}`)
    }
    socket.onmessage = event => {
      if (stopped) return
      try {
        const value = JSON.parse(String(event.data)) as Hardware
        if (value && value.timestamp) {
          onHardware(value)
          onLiveChange(true)
        }
      } catch {
        // Ignore malformed telemetry frames without crashing the UI shell
      }
    }
    socket.onclose = () => {
      if (stopped) return
      onLiveChange(false)
      timer = setTimeout(connect, 1800)
    }
  }

  connect()

  return () => {
    stopped = true
    if (timer) clearTimeout(timer)
    socket?.close()
  }
}

export function appendTelemetrySample(
  previous: TelemetrySample[],
  hardware: Hardware,
): TelemetrySample[] {
  if (previous.at(-1)?.timestamp === hardware.timestamp) return previous
  const gpu = hardware.gpus[0]
  const vramPct =
    gpu?.total_bytes && gpu.used_bytes != null && gpu.total_bytes > 0
      ? Math.round((gpu.used_bytes / gpu.total_bytes) * 1000) / 10
      : null
  return [
    ...previous.slice(-59),
    {
      timestamp: hardware.timestamp,
      cpu: hardware.cpu?.percent ?? null,
      ram: hardware.ram?.percent ?? 0,
      gpu: gpu?.percent ?? null,
      vram: vramPct,
      disk: hardware.disk?.percent ?? 0,
    },
  ]
}

export function asArray<T>(input: unknown, ...keys: string[]): T[] {
  if (Array.isArray(input)) return input as T[]
  if (input && typeof input === 'object') {
    const record = input as Record<string, unknown>
    for (const key of keys) {
      if (Array.isArray(record[key])) return record[key] as T[]
    }
    if (Array.isArray(record.items)) return record.items as T[]
  }
  return []
}

export function parseJsonField<T>(direct: T | undefined, rawJson: string | undefined, fallback: T): T {
  if (direct !== undefined && direct !== null) return direct
  if (!rawJson) return fallback
  try {
    return JSON.parse(rawJson) as T
  } catch {
    return fallback
  }
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return '—'
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`
}

export function formatPct(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—'
  return `${Math.round(value)}%`
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString()
}

export function statusTone(status: string | undefined): 'emerald' | 'amber' | 'rose' | 'cyan' | 'purple' | 'indigo' | 'muted' {
  const s = (status ?? '').toUpperCase()
  if (
    ['COMPLETED', 'PASSED', 'VERIFIED', 'APPROVED', 'APPROVED_STAGED', 'EXPORTED', 'ONLINE', 'ACTIVE', 'PROMOTED', 'RESOLVED_UPHELD', 'RESOLVED_REVISED', 'VERIFIED_ISOLATED', 'VERIFIED_NON_SENSITIVE', 'COMMERCIAL_OPEN', 'READY'].includes(s)
  ) {
    return 'emerald'
  }
  if (
    ['RUNNING', 'REASONING', 'REVIEWING', 'RESEARCH', 'IN_REVIEW', 'EXECUTING', 'WORKING', 'ASSIGNED'].includes(s)
  ) {
    return 'cyan'
  }
  if (
    ['SUPERVISED', 'MONITOR', 'IMPROVEMENT', 'CANDIDATE', 'DRAFT', 'QUEUED', 'ENV_PREPARING'].includes(s)
  ) {
    return 'indigo'
  }
  if (
    ['PENDING', 'PENDING_APPROVAL', 'AWAITING_APPROVAL', 'AWAITING_TOOL', 'WAITING_COMPUTE', 'REVISION_REQUIRED', 'REVIEW REQUIRED', 'OPEN', 'UNDER_REVIEW', 'PAUSED', 'CONDITIONAL_COMMERCIAL', 'RESOURCE_BLOCKED', 'UNVERIFIED'].includes(s)
  ) {
    return 'amber'
  }
  if (
    ['FAILED', 'REJECTED', 'DENIED', 'CANCELLED', 'FAULTED', 'SUSPENDED', 'ROLLED_BACK', 'DISPUTED', 'REVOKED', 'VERIFICATION_FAILED', 'REJECTED_SENSITIVE', 'ESCALATED', 'EMERGENCY_STOP'].includes(s)
  ) {
    return 'rose'
  }
  if (['READONLY', 'DEPRECATED', 'ARCHIVED', 'SUPERSEDED', 'IDLE', 'COOLDOWN', 'MANUAL'].includes(s)) {
    return 'muted'
  }
  return 'purple'
}
