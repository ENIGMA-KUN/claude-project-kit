import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Available, Browse, Doctor, HudItem, KeyRow, Status, View } from '../types'

// Live heads-up display for Claude Project Kit. Everything it shows comes from
// `kg.py doctor --json` and `kg.py skills ...` in the session's project folder
// (or the kit's own template folder when the session runs in the kit checkout).

const PANE = 'kit-hud'
const REFRESH_DELAY_MS = 1500
const RUN_TIMEOUT_MS = 60000

const doctorState = atom({ plugin: 'kit-hud', key: 'doctor' } as const, null, { shape: 'doctor-1' })
const statusState = atom(
  { plugin: 'kit-hud', key: 'status' } as const,
  { root: '', kg: '', python: 'python', cwd: '', busy: false, error: '', refreshedAt: 0, note: '' },
  { shape: 'status-1' },
)
const viewState = atom(
  { plugin: 'kit-hud', key: 'view' } as const,
  { tab: 'layers', folder: '', picked: '', refused: '' } as View,
  { shape: 'view-2' },
)
const browseState = atom({ plugin: 'kit-hud', key: 'browse' } as const, null, { shape: 'browse-1' })
const availableState = atom({ plugin: 'kit-hud', key: 'available' } as const, null, { shape: 'available-1' })
const customState = atom({ plugin: 'kit-hud', key: 'keys' } as const, { catalog: [], rows: [] } as { catalog: string[]; rows: KeyRow[] }, { shape: 'keys-1' })

type Engine = EngineInterface

function joinPath(base: string, ...parts: string[]): string {
  const sep = base.includes('\\') ? '\\' : '/'
  return [base.replace(/[\\/]+$/, ''), ...parts].join(sep)
}

function parentOf(path: string): string {
  const trimmed = path.replace(/[\\/]+$/, '')
  const i = Math.max(trimmed.lastIndexOf('/'), trimmed.lastIndexOf('\\'))
  return i > 0 ? trimmed.slice(0, i) : trimmed
}

function cut(text: string, width: number): string {
  if (width <= 1) return ''
  return text.length > width ? `${text.slice(0, Math.max(0, width - 1))}~` : text
}

function ago(ms: number, now: number): string {
  if (!ms) return 'never'
  const s = Math.max(0, Math.round((now - ms) / 1000))
  if (s < 5) return 'just now'
  if (s < 90) return `${s}s ago`
  if (s < 5400) return `${Math.round(s / 60)}m ago`
  return `${Math.round(s / 3600)}h ago`
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

// The same one-liner statusline.py prints, for the status bar and the widget form of the pane.
function lineOf(doc: Doctor): string {
  const layers = Object.fromEntries(doc.layers.map(l => [l.key, l]))
  const item = (layer: string, name: string) => layers[layer]?.items.find(i => i.name === name)
  const parts = [`kit ${doc.kit.version}${doc.kit.update_available ? ` (${doc.kit.latest} available)` : ''}`]
  parts.push(`stop gate ${item('guards', 'stop gate')?.on ? 'on' : 'off'}, research ${item('guards', 'research guard')?.on ? 'on' : 'off'}`)
  const canary = item('loops', 'canary gate')?.state ?? ''
  const compare = /last compare (\w+) \(([^)]*)\)/.exec(canary)
  parts.push(compare ? `canary ${compare[1]} ${compare[2]}` : canary.includes('no runs') || !canary ? 'canary none' : 'canary run, no compare yet')
  const ledger = item('memory', 'task ledger')?.state ?? ''
  const pending = /(\d+) pending/.exec(ledger)
  parts.push(`${plural(pending ? Number(pending[1]) : 0, 'decision')} pending`)
  const recalled = /(\d+) lessons/.exec(item('memory', 'recall on each prompt')?.state ?? '')
  parts.push(`${plural(recalled ? Number(recalled[1]) : 0, 'lesson')} recalled`)
  const tools = item('upkeep', 'watched tools')
  parts.push(tools && !tools.on ? `upkeep: ${tools.state}` : 'upkeep ok')
  if (doc.skill_scan?.flagged) parts.push(`${plural(doc.skill_scan.flagged, 'skill file')} to review`)
  return parts.join(' | ')
}

async function locate($: Engine, cwd: string): Promise<Status> {
  const base: Status = { root: '', kg: '', python: 'python', cwd, busy: false, error: '', refreshedAt: 0, note: '' }
  const candidates = [
    { root: cwd, kg: joinPath(cwd, '.claude', 'kit', 'kg.py'), note: '' },
    { root: joinPath(cwd, 'template'), kg: joinPath(cwd, 'template', '.claude', 'kit', 'kg.py'), note: 'the kit checkout: showing its template folder' },
  ]
  for (const c of candidates) {
    if (!(await $.fs.exists(c.kg))) continue
    let python = 'python'
    try {
      const cfg = JSON.parse(await $.fs.read(joinPath(c.root, '.claude', 'kit', 'config.json'))) as { python?: string }
      if (typeof cfg.python === 'string' && cfg.python.trim()) python = cfg.python.trim()
    } catch {
      // config.json is optional here: the default interpreter name stands
    }
    return { ...base, root: c.root, kg: c.kg, python, note: c.note }
  }
  return base
}

async function runKg($: Engine, st: Status, args: string[], stdin?: string): Promise<{ ok: boolean; out: string; err: string }> {
  try {
    const ran = await $.process.run([st.python, st.kg, '--root', st.root, ...args], {
      cwd: st.root,
      timeoutMs: RUN_TIMEOUT_MS,
      ...(stdin === undefined ? {} : { stdin }),
    })
    return { ok: ran.exitCode === 0, out: ran.stdout, err: ran.stderr || ran.stdout }
  } catch (e) {
    return { ok: false, out: '', err: String(e) }
  }
}

let refreshing = false
let refreshAgain = false
let pending: { cancel: () => void } | null = null

async function refresh($: Engine): Promise<void> {
  if (refreshing) {
    refreshAgain = true
    return
  }
  refreshing = true
  try {
    do {
      refreshAgain = false
      const st = await read($, statusState)
      if (!st.root) return
      const ran = await runKg($, st, ['doctor', '--json'])
      if (!ran.ok) {
        await update($, statusState, s => ({ ...s, error: ran.err.trim().slice(-600) || 'kg.py doctor failed' }))
        continue
      }
      let doc: Doctor
      try {
        doc = JSON.parse(ran.out) as Doctor
      } catch {
        await update($, statusState, s => ({ ...s, error: 'kg.py doctor printed something that is not JSON' }))
        continue
      }
      const now = await $.clock.now()
      await update($, doctorState, () => doc)
      await update($, statusState, s => ({ ...s, error: '', refreshedAt: now }))
      $.ui.status(lineOf(doc))
    } while (refreshAgain)
  } finally {
    refreshing = false
  }
}

function schedule($: Engine): void {
  if (pending) return
  pending = $.clock.after(REFRESH_DELAY_MS, () => {
    pending = null
    void refresh($)
  })
}

async function act($: Engine, args: string[], done?: (out: string) => Promise<void> | void): Promise<void> {
  const st = await read($, statusState)
  if (!st.root || st.busy) return
  await update($, statusState, s => ({ ...s, busy: true, error: '' }))
  try {
    const ran = await runKg($, st, args)
    if (!ran.ok) {
      const line = ran.err.trim().split('\n').filter(Boolean).pop() ?? 'failed'
      $.ui.toast(`kit-hud: ${line.slice(0, 200)}`)
      await update($, statusState, s => ({ ...s, error: ran.err.trim().slice(-600) }))
      return
    }
    if (done) await done(ran.out)
  } finally {
    await update($, statusState, s => ({ ...s, busy: false }))
  }
  await refresh($)
}

async function scan($: Engine): Promise<void> {
  // `kg.py skills scan --json` exits 1 when a file needs acting on (it mirrors guard.py), which is a result, not a failure.
  const st = await read($, statusState)
  if (!st.root || st.busy) return
  await update($, statusState, s => ({ ...s, busy: true, error: '' }))
  try {
    const ran = await runKg($, st, ['skills', 'scan', '--json'])
    let report: { items?: { level: string }[] } | null = null
    try { report = JSON.parse(ran.out) as { items?: { level: string }[] } } catch { report = null }
    if (!report) {
      const line = ran.err.trim().split('\n').filter(Boolean).pop() ?? 'failed'
      $.ui.toast(`kit-hud: ${line.slice(0, 200)}`)
      await update($, statusState, s => ({ ...s, error: ran.err.trim().slice(-600) }))
      return
    }
    const act_ = (report.items ?? []).filter(i => i.level === 'ACT').length
    $.ui.toast(act_ ? `kit-hud: skill scan found ${plural(act_, 'file')} to act on` : 'kit-hud: skill scan found nothing to act on')
  } finally {
    await update($, statusState, s => ({ ...s, busy: false }))
  }
  await refresh($)
}

async function browse($: Engine, folder: string): Promise<void> {
  await act($, ['skills', 'browse', ...(folder ? [folder] : []), '--json'], async out => {
    const data = JSON.parse(out) as Browse
    await update($, browseState, () => data)
    await update($, viewState, v => ({ ...v, folder: data.folder, picked: '', refused: '' }))
    await update($, availableState, () => null)
  })
}

async function pick($: Engine, source: string): Promise<void> {
  await act($, ['skills', 'available', source, '--json'], async out => {
    const data = JSON.parse(out) as Available
    await update($, availableState, () => data)
    await update($, viewState, v => ({ ...v, picked: source, refused: '' }))
  })
}

async function importItem($: Engine, source: string, item: HudItem, force: boolean): Promise<void> {
  const st = await read($, statusState)
  if (!st.root || st.busy) return
  await update($, statusState, s => ({ ...s, busy: true, error: '' }))
  try {
    const ran = await runKg($, st, ['skills', 'import', source, item.name, '--kind', item.kind, ...(force ? ['--force'] : []), '--json'])
    let result: { refused?: boolean; findings?: { file: string; level: string; findings: { rule: string; detail: string }[] }[] } = {}
    try {
      result = JSON.parse(ran.out)
    } catch {
      // a refusal with no JSON is reported through stderr below
    }
    if (result.refused) {
      const first = result.findings?.find(f => f.level === 'ACT')?.findings[0]
      $.ui.toast(`kit-hud: ${item.name} not imported: ${first ? `${first.rule}, ${first.detail}` : 'findings to act on'}. Read it first; "import anyway" records it as reviewed.`)
      await update($, viewState, v => ({ ...v, refused: `${item.kind}:${item.name}` }))
      return
    }
    if (!ran.ok) {
      const line = ran.err.trim().split('\n').filter(Boolean).pop() ?? 'failed'
      $.ui.toast(`kit-hud: ${line.slice(0, 200)}`)
      return
    }
    const review = result.findings?.length ?? 0
    $.ui.toast(`kit-hud: imported ${item.kind} ${item.name}${review ? ` (${plural(review, 'file')} with findings to review, recorded as reviewed)` : ''}`)
    await update($, viewState, v => ({ ...v, refused: '' }))
    const again = await runKg($, st, ['skills', 'available', source, '--json'])
    if (again.ok) {
      const data = JSON.parse(again.out) as Available
      await update($, availableState, () => data)
    }
  } finally {
    await update($, statusState, s => ({ ...s, busy: false }))
  }
  await refresh($)
}

const CUSTOM_KEYS = 'custom-key-names'
const KEY_NAME = /^[A-Za-z_][A-Za-z0-9_]{0,127}$/

async function customKeyNames($: Engine): Promise<string[]> {
  const got = await $.store.get(CUSTOM_KEYS)
  return Array.isArray(got) ? got.filter((n): n is string => typeof n === 'string' && KEY_NAME.test(n)) : []
}

// The value is handed to kg.py on stdin and forgotten: nothing of it reaches $.state, the store, a toast or a drawing.
async function storeKey($: Engine, name: string, value: string): Promise<void> {
  const st = await read($, statusState)
  if (!st.root || st.busy) return
  if (!KEY_NAME.test(name)) {
    $.ui.toast(`kit-hud: ${name || '(empty)'} is not an environment variable name (letters, digits, underscores)`)
    return
  }
  if (!value.trim()) {
    $.ui.toast(`kit-hud: nothing typed for ${name}`)
    return
  }
  await update($, statusState, s => ({ ...s, busy: true, error: '' }))
  try {
    const ran = await runKg($, st, ['keys', 'set', name, '--json'], value)
    if (!ran.ok) {
      const line = ran.err.trim().split('\n').filter(Boolean).pop() ?? 'failed'
      $.ui.toast(`kit-hud: ${line.slice(0, 200)}`)
      return
    }
    $.ui.toast(`kit-hud: ${name} stored in your user environment; programs started from now on see it, Claude Code after a restart`)
    const names = await customKeyNames($)
    const custom = await read($, customState)
    if (!custom.catalog.includes(name) && !names.includes(name)) {
      await $.store.set(CUSTOM_KEYS, [...names, name])
    }
  } finally {
    await update($, statusState, s => ({ ...s, busy: false }))
  }
  await refreshKeys($)
  await refresh($)
}

async function addCustomKeyName($: Engine, raw: string): Promise<void> {
  const name = raw.trim()
  if (!KEY_NAME.test(name)) {
    $.ui.toast(`kit-hud: ${name || '(empty)'} is not an environment variable name (letters, digits, underscores)`)
    return
  }
  const names = await customKeyNames($)
  if (!names.includes(name)) await $.store.set(CUSTOM_KEYS, [...names, name])
  await refreshKeys($)
}

async function refreshKeys($: Engine): Promise<void> {
  const st = await read($, statusState)
  if (!st.root) return
  const names = await customKeyNames($)
  const ran = await runKg($, st, ['keys', 'list', ...names, '--json'])
  if (!ran.ok) return
  try {
    const rows = JSON.parse(ran.out) as KeyRow[]
    await update($, customState, () => ({ catalog: rows.filter(r => r.purpose).map(r => r.name), rows }))
  } catch {
    // a listing that is not JSON leaves the last one standing
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const st = await locate($, e.cwd)
    await update($, statusState, () => st)
    await $.command.register({ name: 'kit-hud', description: 'Open the Claude Project Kit heads-up display' })
    if (st.root) {
      void $.ui.open({ id: PANE, title: 'Kit HUD' })
      void refresh($)
      void refreshKeys($)
    }
    return next(e)
  })

  on('command.run', { command: 'kit-hud' }, async $ => {
    const st = await read($, statusState)
    if (!st.root) {
      const cwd = st.cwd || (await $.session.cwd())
      const found = await locate($, cwd)
      await update($, statusState, () => found)
    }
    await $.ui.open({ id: PANE, title: 'Kit HUD', focus: true })
    void refresh($)
    return { text: 'Kit HUD pane opened.' }
  })

  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    schedule($)
    return ran
  }).catch(($, e, next) => next(e))

  on('turn.complete', async ($, e, next) => {
    if (pending) {
      pending.cancel()
      pending = null
    }
    void refresh($)
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button, Input } = $.ui.resolve(e)
    const st = await read($, statusState)
    const doc = await read($, doctorState)
    const view = await read($, viewState)
    const keys = await read($, customState)
    const now = await $.clock.now()
    const cols = Math.max(30, e.props.bodyColumns ?? e.viewport?.columns ?? 80)

    if (!st.root) {
      return (
        <Box flexDirection="column">
          <Text bold>Kit HUD</Text>
          <Text>No project kit in {st.cwd || 'this folder'}.</Text>
          <Text dimColor>Install it with `python install.py .` from a claude-project-kit checkout, then run /kit-init.</Text>
          <Button
            key="relocate"
            onPress={async () => {
              const found = await locate($, st.cwd || (await $.session.cwd()))
              await update($, statusState, () => found)
              void refresh($)
            }}
          >
            Look again
          </Button>
        </Box>
      )
    }

    if (e.props.placement === 'widget') {
      return (
        <Box flexDirection="column">
          <Text bold>Kit HUD</Text>
          <Text wrap="wrap">{doc ? lineOf(doc) : st.error ? `error: ${st.error.slice(0, 120)}` : 'gathering status...'}</Text>
        </Box>
      )
    }

    const header = (
      <Box flexDirection="column">
        <Box gap={1} flexWrap="wrap">
          <Text bold>Kit HUD</Text>
          <Text dimColor>{doc ? `kit ${doc.kit.version}${doc.kit.update_available ? ` (${doc.kit.latest} available)` : ''}` : ''}</Text>
          <Text dimColor>{st.busy ? 'working...' : `refreshed ${ago(st.refreshedAt, now)}`}</Text>
        </Box>
        <Text dimColor wrap="truncate-start">{st.root}</Text>
        {st.note ? <Text dimColor>{st.note}</Text> : null}
        {st.error ? <Text color="text-danger" wrap="wrap">{st.error.slice(-300)}</Text> : null}
        <Box gap={1} flexWrap="wrap">
          <Button key="tab-layers" variant={view.tab === 'layers' ? 'primary' : 'secondary'} onPress={() => update($, viewState, v => ({ ...v, tab: 'layers' as const }))}>
            Layers
          </Button>
          <Button key="tab-skills" variant={view.tab === 'skills' ? 'primary' : 'secondary'} onPress={() => update($, viewState, v => ({ ...v, tab: 'skills' as const }))}>
            Skills
          </Button>
          <Button
            key="tab-import"
            variant={view.tab === 'import' ? 'primary' : 'secondary'}
            onPress={async () => {
              await update($, viewState, v => ({ ...v, tab: 'import' as const }))
              const current = await read($, browseState)
              if (!current) await browse($, '')
            }}
          >
            Import
          </Button>
          <Button key="refresh" onPress={() => refresh($)}>
            Refresh
          </Button>
        </Box>
      </Box>
    )

    if (!doc) {
      return (
        <Box flexDirection="column">
          {header}
          <Text dimColor>{st.error ? 'kg.py doctor failed; see above.' : 'Running kg.py doctor...'}</Text>
        </Box>
      )
    }

    if (view.tab === 'layers') {
      return (
        <Box flexDirection="column">
          {header}
          {doc.layers.map(layer => (
            <Box key={`layer-${layer.key}`} flexDirection="column" marginTop={1}>
              <Box gap={1}>
                <Text bold>{layer.title}</Text>
                <Text dimColor>{`${layer.on}/${layer.of} on`}</Text>
              </Box>
              {layer.items.map(item => (
                <Box key={`item-${layer.key}-${item.name}`} gap={1}>
                  <Text color={item.on ? 'text-success' : 'text-muted'}>{item.on ? '●' : '○'}</Text>
                  <Text>{item.name}</Text>
                  {item.toggle ? (
                    <Button key={`layer-${item.toggle}`} plain dimColor onPress={() => act($, [item.toggle ?? '', item.on ? 'off' : 'on', '--json'])}>
                      {item.on ? '[switch off]' : '[switch on]'}
                    </Button>
                  ) : null}
                  {item.state ? <Text dimColor wrap="wrap">{cut(item.state, cols - item.name.length - (item.toggle ? 20 : 6))}</Text> : null}
                </Box>
              ))}
            </Box>
          ))}
          <Box flexDirection="column" marginTop={1}>
            <Box gap={1}>
              <Text bold>Keys</Text>
              <Text dimColor>environment variables the tools expect; set or not, never the value</Text>
            </Box>
            {(keys.rows.length ? keys.rows : doc.keys ?? []).map(row => (
              <Box key={`key-row-${row.name}`} flexDirection="column">
                <Box gap={1} flexWrap="wrap">
                  <Text color={row.set ? 'text-success' : 'text-muted'}>{row.set ? '●' : '○'}</Text>
                  <Text>{row.name}</Text>
                  <Text dimColor>{row.user ? 'set (user environment)' : row.process ? 'set in this session only' : 'not set'}</Text>
                  {row.purpose ? <Text dimColor wrap="wrap">{cut(row.purpose, cols - row.name.length - 30)}</Text> : null}
                </Box>
                <Box paddingLeft={2}>
                  <Input
                    key={`key-${row.name}`}
                    placeholder={row.set ? 'paste a new value to replace it' : 'paste the key and press Enter'}
                    submitLabel="store"
                    value=""
                    onSubmit={value => storeKey($, row.name, value)}
                  />
                </Box>
              </Box>
            ))}
            <Box gap={1} paddingLeft={2} flexWrap="wrap">
              <Text dimColor>add another:</Text>
              <Input key="key-new-name" placeholder="VARIABLE_NAME" submitLabel="add" value="" onSubmit={value => addCustomKeyName($, value)} />
            </Box>
            <Text dimColor wrap="wrap">A key goes to your user environment on this machine (kg.py keys set, value on stdin), never into the repository or a file in the project.</Text>
          </Box>
          {doc.warnings.length > 0 ? (
            <Box flexDirection="column" marginTop={1}>
              <Text bold>Warnings</Text>
              {doc.warnings.map((w, i) => (
                <Text key={`warn-${i}`} color="text-warning" wrap="wrap">
                  {w}
                </Text>
              ))}
            </Box>
          ) : null}
        </Box>
      )
    }

    if (view.tab === 'skills') {
      const groups: { kind: HudItem['kind']; title: string }[] = [
        { kind: 'skill', title: 'Skills' },
        { kind: 'command', title: 'Commands' },
        { kind: 'agent', title: 'Agents' },
      ]
      return (
        <Box flexDirection="column">
          {header}
          <Box gap={1} marginTop={1} flexWrap="wrap">
            <Text dimColor>
              {doc.skill_scan.flagged ? `skill scan: ${plural(doc.skill_scan.flagged, 'file')} to act on` : `skill scan: nothing open${doc.skill_scan.last ? `, last ${doc.skill_scan.last.slice(0, 10)}` : ''}`}
            </Text>
            <Button key="scan" onPress={() => scan($)}>
              Scan now
            </Button>
          </Box>
          {groups.map(g => {
            const rows = doc.skills.filter(i => i.kind === g.kind)
            return (
              <Box key={`group-${g.kind}`} flexDirection="column" marginTop={1}>
                <Box gap={1}>
                  <Text bold>{g.title}</Text>
                  <Text dimColor>{String(rows.length)}</Text>
                </Box>
                {rows.length === 0 ? <Text dimColor>none</Text> : null}
                {rows.map(item => (
                  <Box key={`row-${item.kind}-${item.source}-${item.name}`} gap={1} flexWrap="wrap">
                    <Text color={item.enabled ? 'text-success' : 'text-muted'}>{item.enabled ? 'on ' : 'off'}</Text>
                    <Text>{item.name}</Text>
                    <Text dimColor>{item.source + (item.kit ? ' [kit]' : '')}</Text>
                    {item.toggle ? (
                      <Button key={`toggle-${item.name}`} plain dimColor onPress={() => act($, ['skills', item.enabled ? 'off' : 'on', item.name, '--json'])}>
                        {item.enabled ? '[switch off]' : '[switch on]'}
                      </Button>
                    ) : item.source.startsWith('plugin') ? (
                      <Text dimColor>/plugin to switch</Text>
                    ) : null}
                    {item.description ? <Text dimColor wrap="wrap">{cut(item.description, cols - 8)}</Text> : null}
                  </Box>
                ))}
              </Box>
            )
          })}
          <Box flexDirection="column" marginTop={1}>
            <Box gap={1}>
              <Text bold>Hooks</Text>
              <Text dimColor>{String(doc.hooks.length)}</Text>
            </Box>
            {doc.hooks.length === 0 ? <Text dimColor>none registered</Text> : null}
            {doc.hooks.map((hook, i) => (
              <Box key={`hook-${i}`} gap={1} flexWrap="wrap">
                <Text color="text-success">{hook.event}</Text>
                {hook.matcher ? <Text dimColor>{cut(hook.matcher, 30)}</Text> : null}
                <Text dimColor>{hook.source + (hook.kit ? ' [kit]' : '')}</Text>
                <Text dimColor wrap="truncate">{cut(hook.command, cols - 10)}</Text>
              </Box>
            ))}
          </Box>
        </Box>
      )
    }

    const listing = await read($, browseState)
    const available = await read($, availableState)
    return (
      <Box flexDirection="column">
        {header}
        <Box flexDirection="column" marginTop={1}>
          <Box gap={1} flexWrap="wrap">
            <Text bold>Browse</Text>
            <Text dimColor wrap="truncate-start">{listing?.folder ?? parentOf(st.root)}</Text>
            <Button key="up" onPress={() => browse($, listing?.parent || parentOf(listing?.folder ?? st.root))}>
              Up
            </Button>
            {listing?.template ? (
              <Button key="pick-kit" onPress={() => pick($, 'kit')}>
                Kit template
              </Button>
            ) : null}
          </Box>
          {!listing ? <Text dimColor>Listing folders...</Text> : null}
          {listing?.entries.map(entry => {
            const counts = [entry.skills ? plural(entry.skills, 'skill') : '', entry.commands ? plural(entry.commands, 'command') : '', entry.agents ? plural(entry.agents, 'agent') : '']
              .filter(Boolean)
              .join(', ')
            return (
              <Box key={`entry-${entry.path}`} gap={1} flexWrap="wrap">
                <Button key={`pick-${entry.path}`} plain dimColor={!entry.claude} onPress={() => pick($, entry.path)}>
                  {entry.name}
                </Button>
                <Text dimColor>{entry.current ? 'this project' : counts || (entry.claude ? 'nothing to import' : 'no .claude folder')}</Text>
                {entry.kit ? <Text dimColor>[kit]</Text> : null}
                <Button key={`open-${entry.path}`} plain dimColor onPress={() => browse($, entry.path)}>
                  open
                </Button>
              </Box>
            )
          })}
        </Box>
        {available ? (
          <Box flexDirection="column" marginTop={1}>
            <Box gap={1}>
              <Text bold>{available.label}</Text>
              <Text dimColor wrap="truncate-start">{available.folder}</Text>
            </Box>
            {available.same_project ? <Text dimColor>This is the current project.</Text> : null}
            {available.items.length === 0 ? <Text dimColor>Nothing to import here.</Text> : null}
            {available.items.map(item => {
              const refused = view.refused === `${item.kind}:${item.name}`
              return (
                <Box key={`avail-${item.kind}-${item.name}`} gap={1} flexWrap="wrap">
                  <Text dimColor>{item.kind}</Text>
                  <Text>{item.name}</Text>
                  {item.installed ? (
                    <Text dimColor>installed here</Text>
                  ) : available.same_project ? null : (
                    <Button key={`import-${item.kind}-${item.name}`} plain onPress={() => importItem($, view.picked, item, false)}>
                      [import]
                    </Button>
                  )}
                  {refused ? (
                    <Button key={`force-${item.kind}-${item.name}`} plain onPress={() => importItem($, view.picked, item, true)}>
                      [import anyway]
                    </Button>
                  ) : null}
                  {item.description ? <Text dimColor wrap="wrap">{cut(item.description, cols - 12)}</Text> : null}
                </Box>
              )
            })}
          </Box>
        ) : null}
      </Box>
    )
  })
}
