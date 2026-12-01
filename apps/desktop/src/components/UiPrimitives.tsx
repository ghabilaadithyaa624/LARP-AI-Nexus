import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import { statusTone } from '../api'

export type Tone = 'emerald' | 'amber' | 'rose' | 'cyan' | 'purple' | 'indigo' | 'muted'

export function StatusPill({
  label,
  tone,
}: {
  label: string
  tone?: Tone
}) {
  const resolved = tone ?? statusTone(label)
  return (
    <span className={`nx-pill nx-pill-${resolved}`}>
      <i className="nx-pill-dot" aria-hidden="true" />
      <span>{label}</span>
    </span>
  )
}

export function PageHeader({
  title,
  subtitle,
  badge,
  actions,
}: {
  title: string
  subtitle: string
  badge?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="nx-page-header">
      <div>
        <div className="nx-title-row">
          <h1>{title}</h1>
          {badge}
        </div>
        <p>{subtitle}</p>
      </div>
      {actions && <div className="nx-header-actions">{actions}</div>}
    </div>
  )
}

export function MetricCard({
  label,
  value,
  hint,
  icon: Icon,
  accent = 'purple',
  spark,
}: {
  label: string
  value: string | number
  hint?: string
  icon: LucideIcon
  accent?: 'purple' | 'indigo' | 'cyan' | 'emerald' | 'amber' | 'rose'
  spark?: ReactNode
}) {
  return (
    <article className={`nx-card nx-metric nx-accent-${accent}`}>
      <div className="nx-metric-top">
        <span className="nx-icon-box">
          <Icon size={16} strokeWidth={1.8} />
        </span>
        <span className="nx-metric-label">{label}</span>
      </div>
      <div className="nx-metric-value">{value}</div>
      {hint && (
        <p className="nx-metric-hint" title={hint}>
          {hint}
        </p>
      )}
      {spark && <div className="nx-spark">{spark}</div>}
    </article>
  )
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon: LucideIcon
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className="nx-empty">
      <span className="nx-icon-box nx-icon-lg">
        <Icon size={20} strokeWidth={1.7} />
      </span>
      <strong>{title}</strong>
      <p>{description}</p>
      {action}
    </div>
  )
}

export function NoticeBanner({
  tone = 'cyan',
  message,
  onDismiss,
}: {
  tone?: Tone
  message: string
  onDismiss?: () => void
}) {
  if (!message) return null
  return (
    <div className={`nx-notice nx-notice-${tone}`} role="status">
      <span>{message}</span>
      {onDismiss && (
        <button type="button" className="nx-btn nx-btn-ghost nx-btn-xs" onClick={onDismiss}>
          Dismiss
        </button>
      )}
    </div>
  )
}

export function TelemetryPlot({
  data,
  colors,
  height,
  grid = false,
}: {
  data: (number | null)[][]
  colors: string[]
  height: number
  grid?: boolean
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const draw = () => {
      const width = canvas.clientWidth
      const ratio = window.devicePixelRatio || 1
      canvas.width = width * ratio
      canvas.height = height * ratio
      const ctx = canvas.getContext('2d')
      if (!ctx || !width) return
      ctx.scale(ratio, ratio)
      const inset = 3
      const chartHeight = height - inset * 2
      if (grid) {
        ctx.lineWidth = 1
        ctx.strokeStyle = 'rgba(139, 92, 246, 0.14)'
        for (let idx = 0; idx < 5; idx++) {
          const y = Math.round(inset + chartHeight * (idx / 4)) + 0.5
          ctx.beginPath()
          ctx.moveTo(0, y)
          ctx.lineTo(width, y)
          ctx.stroke()
        }
      }
      data.forEach((series, seriesIndex) => {
        const step = width / (grid ? 59 : Math.max(series.length - 1, 1))
        const start = grid ? width - step * (series.length - 1) : 0
        const color = colors[seriesIndex] ?? '#22d3ee'
        let connected = false
        ctx.beginPath()
        ctx.strokeStyle = color
        ctx.lineWidth = grid ? 2 : 1.5
        ctx.lineJoin = 'round'
        series.forEach((point, idx) => {
          if (point === null || !Number.isFinite(point)) {
            connected = false
            return
          }
          const clamped = Math.max(0, Math.min(100, point))
          const x = start + step * idx
          const y = inset + chartHeight * (1 - clamped / 100)
          if (connected) ctx.lineTo(x, y)
          else ctx.moveTo(x, y)
          connected = true
        })
        ctx.stroke()
        const last = series.at(-1)
        if (last != null && Number.isFinite(last) && grid) {
          const clamped = Math.max(0, Math.min(100, last))
          ctx.beginPath()
          ctx.fillStyle = color
          ctx.arc(width - 2, inset + chartHeight * (1 - clamped / 100), 2.5, 0, 2 * Math.PI)
          ctx.fill()
        }
      })
    }
    draw()
    const observer = new ResizeObserver(draw)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [data, colors, grid, height])

  return <canvas ref={ref} aria-hidden="true" style={{ width: '100%', height }} />
}
