import {
  Activity,
  AlertOctagon,
  Bot,
  Brain,
  Cpu,
  FlaskConical,
  GitPullRequest,
  GraduationCap,
  LayoutDashboard,
  Link2,
  Settings2,
  ShieldCheck,
  Swords,
  Wrench,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { PageId } from './types'

export interface NavEntry {
  id: PageId
  label: string
  subtitle: string
  section: string
  icon: LucideIcon
}

export interface NavSection {
  label: string
  entries: NavEntry[]
}

export const NAV_SECTIONS: NavSection[] = [
  {
    label: 'Command',
    entries: [
      {
        id: 'command',
        label: 'Command Centre',
        subtitle: 'Mission control, agent states & founder launchpad',
        section: 'Command',
        icon: LayoutDashboard,
      },
      {
        id: 'council',
        label: 'Intelligence Council',
        subtitle: '5-agent charters, delegation DAG & review outcomes',
        section: 'Command',
        icon: Bot,
      },
      {
        id: 'operations',
        label: 'Live Operations',
        subtitle: 'Operating modes, monitor daemon & task checkpoints',
        section: 'Command',
        icon: Activity,
      },
    ],
  },
  {
    label: 'Research & Evaluation',
    entries: [
      {
        id: 'bridge',
        label: 'Corporation Connection',
        subtitle: 'Read-only LARP AI OS telemetry, projects & eval ingestion',
        section: 'Research & Evaluation',
        icon: Link2,
      },
      {
        id: 'research',
        label: 'Research Laboratory',
        subtitle: 'PROMETHEUS hypothesis & sandboxed experimentation',
        section: 'Research & Evaluation',
        icon: FlaskConical,
      },
      {
        id: 'arena',
        label: 'Model Arena',
        subtitle: 'Frozen benchmark suites & local model comparative rankings',
        section: 'Research & Evaluation',
        icon: Swords,
      },
      {
        id: 'failures',
        label: 'Failure Intelligence',
        subtitle: '14-class taxonomy & isolated root-cause reproduction',
        section: 'Research & Evaluation',
        icon: AlertOctagon,
      },
    ],
  },
  {
    label: 'Engineering & Brain',
    entries: [
      {
        id: 'skills',
        label: 'Engineering Skill Factory',
        subtitle: 'Reusable engineering skills & ARGUS independent verification',
        section: 'Engineering & Brain',
        icon: Wrench,
      },
      {
        id: 'brain',
        label: 'Organizational Brain',
        subtitle: 'LARP-Nexus-Brain 11-folder Obsidian vault & hybrid search',
        section: 'Engineering & Brain',
        icon: Brain,
      },
      {
        id: 'training',
        label: 'Training Laboratory',
        subtitle: 'Specialist gap analysis, dataset factory & training plans',
        section: 'Engineering & Brain',
        icon: GraduationCap,
      },
      {
        id: 'proposals',
        label: 'Improvement Proposals',
        subtitle: '12-stage isolated patch verification & staging pipeline',
        section: 'Engineering & Brain',
        icon: GitPullRequest,
      },
    ],
  },
  {
    label: 'Governance & System',
    entries: [
      {
        id: 'security',
        label: 'Approvals & Security',
        subtitle: 'Founder SHA-256 approvals, least privilege & audit chain',
        section: 'Governance & System',
        icon: ShieldCheck,
      },
      {
        id: 'hardware',
        label: 'Hardware Monitor',
        subtitle: 'Live WebSocket CPU/RAM/RTX 3050 telemetry & compute governor',
        section: 'Governance & System',
        icon: Cpu,
      },
      {
        id: 'settings',
        label: 'Settings',
        subtitle: 'Operating defaults, Ollama configuration & Corporation paths',
        section: 'Governance & System',
        icon: Settings2,
      },
    ],
  },
]

export const ALL_PAGES: NavEntry[] = NAV_SECTIONS.flatMap(section => section.entries)
