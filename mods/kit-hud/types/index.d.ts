export type LayerItem = { name: string; on: boolean; state: string; toggle?: string }
export type Layer = { key: string; title: string; on: number; of: number; items: LayerItem[] }
export type HudItem = {
  name: string
  kind: 'skill' | 'command' | 'agent'
  source: string
  path: string
  enabled: boolean
  kit: boolean
  description: string
  toggle: boolean
  installed?: boolean
}
export type HudHook = { event: string; matcher: string; type: string; command: string; source: string; kit: boolean }
export type KeyRow = { name: string; purpose: string; set: boolean; user: boolean | null; process: boolean; where: string }
export type Doctor = {
  root: string
  kit: { version: string; latest: string; update_available: boolean; initialized: boolean; project: string }
  layers: Layer[]
  skills: HudItem[]
  hooks: HudHook[]
  warnings: string[]
  statusline: { wired: boolean; where: string; other: boolean }
  skill_scan: { flagged: number; act: number; review: number; last: string }
  keys?: KeyRow[]
  generated: string
}
export type BrowseEntry = {
  name: string
  path: string
  kit: boolean
  claude: boolean
  skills: number
  commands: number
  agents: number
  current: boolean
}
export type Browse = { folder: string; parent: string; entries: BrowseEntry[]; template: string }
export type Available = { folder: string; label: string; kit: boolean; items: HudItem[]; same_project: boolean }
export type Status = {
  root: string
  kg: string
  python: string
  cwd: string
  busy: boolean
  error: string
  refreshedAt: number
  note: string
}
export type View = { tab: 'layers' | 'skills' | 'import'; folder: string; picked: string; refused: string }

declare module 'claude-code' {
  interface PluginState {
    'kit-hud': {
      doctor: Shaped<Doctor | null>
      status: Shaped<Status>
      view: Shaped<View>
      browse: Shaped<Browse | null>
      available: Shaped<Available | null>
      keys: Shaped<{ catalog: string[]; rows: KeyRow[] }>
    }
  }
}
