import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

const KEYS = [
  { name: 'ELEVENLABS_API_KEY', purpose: 'ElevenLabs narrator', set: false, user: false, process: false, where: '' },
  { name: 'GITHUB_TOKEN', purpose: 'upkeep.py rate limit', set: true, user: true, process: false, where: 'user' },
]

const DOC = {
  root: '/p',
  kit: { version: '1.5.0', latest: '', update_available: false, initialized: true, project: 'demo' },
  layers: [
    { key: 'memory', title: 'Memory', on: 2, of: 2, items: [{ name: 'knowledge graph', on: true, state: '3 active of 3 nodes' }, { name: 'task ledger', on: true, state: 'branch main: 2 pending, 1 approved decisions' }] },
    { key: 'loops', title: 'Loops', on: 1, of: 1, items: [{ name: 'canary gate', on: true, state: '2 probes, last compare SAME (2026-12-01)' }] },
    { key: 'guards', title: 'Guards', on: 2, of: 3, items: [{ name: 'stop gate', on: true, state: 'verify.fast: pytest -q' }, { name: 'research guard', on: false, state: 'off' }, { name: 'author mode', on: true, state: 'no Claude trailer in commits or PRs (user settings)', toggle: 'author' }] },
    { key: 'judged', title: 'Judged compute', on: 0, of: 1, items: [{ name: 'second opinion', on: false, state: 'off' }] },
    { key: 'upkeep', title: 'Upkeep', on: 1, of: 2, items: [{ name: 'watched tools', on: true, state: '0 watched' }, { name: 'status line', on: false, state: 'not wired' }] },
  ],
  skills: [
    { name: 'learn', kind: 'skill', source: 'project', path: '.claude/skills/learn/SKILL.md', enabled: true, kit: true, description: 'Record a lesson', toggle: true },
    { name: 'tidy', kind: 'skill', source: 'plugin:acme', path: '/x/skills/tidy/SKILL.md', enabled: true, kit: false, description: '', toggle: false },
    { name: 'verifier', kind: 'agent', source: 'project', path: '.claude/agents/verifier.md', enabled: true, kit: true, description: '', toggle: false },
  ],
  hooks: [{ event: 'Stop', matcher: '', type: 'command', command: 'python kit_hook.py stop', source: 'project', kit: true }],
  warnings: [],
  statusline: { wired: false, where: '', other: false },
  skill_scan: { flagged: 0, act: 0, review: 0, last: '' },
  keys: KEYS,
  generated: '2026-12-05T10:00:00',
}

const PANE = {
  plugin: 'kit-hud',
  component: 'Pane',
  requestId: 'kit-hud',
  props: { title: 'Kit HUD', isFocused: false, bodyColumns: 80, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

type Call = { argv: string[]; stdin?: string }

function stub(on: On, calls: Call[]) {
  mock.clock(on)
  mock.store(on)
  on('command.register', () => ({ value: { command: 'kit-hud' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path.endsWith('kg.py') && !e.path.includes('template') }))
  on('fs.read', () => ({ value: JSON.stringify({ python: 'py' }) }))
  on('process.run', (_, e) => {
    calls.push({ argv: [...e.argv], stdin: e.init?.stdin })
    const isKeys = e.argv.includes('keys')
    const stdout = isKeys && e.argv.includes('set') ? JSON.stringify({ name: e.argv[e.argv.indexOf('set') + 1], outcome: 'stored' }) : isKeys ? JSON.stringify(KEYS) : JSON.stringify(DOC)
    return { value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
}

test('the pane draws the five layers from kg.py doctor on the desktop and in the terminal', async ($, on) => {
  const calls: Call[] = []
  stub(on, calls)
  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  for (const surface of ['desktop', 'terminal'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    await ui.press({ key: 'refresh' })
    expect(calls.some(c => c.argv[0] === 'py' && c.argv.includes('doctor') && c.argv.includes('--json'))).toBe(true)
    for (const title of ['Memory', 'Loops', 'Guards', 'Judged compute', 'Upkeep']) {
      expect((await ui.find({ type: 'Text', text: new RegExp(`^${title}$`) }))?.text).toBe(title)
    }
    expect(await ui.find({ type: 'Text', text: /verify\.fast: pytest -q/ })).toBeDefined()
    await ui.unmount()
  }
})

test('a skill switch in the pane runs kg.py skills off and plugin skills point at /plugin', async ($, on) => {
  const calls: Call[] = []
  stub(on, calls)
  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'refresh' })
  await ui.press({ key: 'tab-skills' })
  expect(await ui.find({ type: 'Text', text: /\/plugin to switch/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Stop$/ })).toBeDefined()
  await ui.press({ key: 'toggle-learn' })
  const toggle = calls.find(c => c.argv.includes('skills') && c.argv.includes('off'))
  expect(toggle).toBeDefined()
  expect(toggle?.argv.slice(-4)).toEqual(['skills', 'off', 'learn', '--json'])
  await ui.unmount()
})

test('the Keys section shows set or not set, stores a typed key through stdin and never draws it', async ($, on) => {
  const calls: Call[] = []
  stub(on, calls)
  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'refresh' })
  expect(await ui.find({ type: 'Text', text: /^Keys$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^GITHUB_TOKEN$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /set \(user environment\)/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /not set/ })).toBeDefined()
  expect(await ui.find({ type: 'Input', key: 'key-ELEVENLABS_API_KEY' })).toBeDefined()

  await ui.input({ key: 'key-ELEVENLABS_API_KEY', text: 'secret-abc-123' })
  const stored = calls.find(c => c.argv.includes('keys') && c.argv.includes('set'))
  expect(stored).toBeDefined()
  expect(stored?.argv.slice(-4)).toEqual(['keys', 'set', 'ELEVENLABS_API_KEY', '--json'])
  expect(stored?.stdin).toBe('secret-abc-123')
  expect(stored?.argv.join(' ')).not.toContain('secret-abc-123')
  expect(await ui.find({ type: 'Text', text: /secret-abc-123/ })).toBeUndefined()
  const drawn = JSON.stringify(await ui.drawn())
  expect(drawn).not.toContain('secret-abc-123')

  await ui.input({ key: 'key-new-name', text: 'MY_SERVICE_TOKEN' })
  const listed = calls.filter(c => c.argv.includes('keys') && c.argv.includes('list')).pop()
  expect(listed?.argv).toContain('MY_SERVICE_TOKEN')
  await ui.unmount()
})

test('Scan now reads the report even when the scan exits 1, and reports what it found instead of a failure', async ($, on) => {
  const calls: Call[] = []
  mock.clock(on)
  mock.store(on)
  on('command.register', () => ({ value: { command: 'kit-hud' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.status', () => ({ value: undefined }))
  const toasts: string[] = []
  on('ui.toast', (_, e) => { toasts.push(String(e.text ?? e.message ?? e)); return { value: undefined } })
  on('fs.exists', (_, e) => ({ value: e.path.endsWith('kg.py') && !e.path.includes('template') }))
  on('fs.read', () => ({ value: JSON.stringify({ python: 'py' }) }))
  on('process.run', (_, e) => {
    calls.push({ argv: [...e.argv], stdin: e.init?.stdin })
    if (e.argv.includes('skills') && e.argv.includes('scan')) {
      return { value: { exitCode: 1, stdout: JSON.stringify({ items: [{ level: 'ACT' }, { level: 'REVIEW' }] }), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    }
    return { value: { exitCode: 0, stdout: JSON.stringify(DOC), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'refresh' })
  await ui.press({ key: 'tab-skills' })
  await ui.press({ key: 'scan' })
  expect(toasts.some(t => /to act on/.test(t))).toBe(true)
  expect(toasts.some(t => t.trim() === 'kit-hud: }')).toBe(false)
  const scanAt = calls.findIndex(c => c.argv.includes('scan'))
  expect(calls.some((c, i) => i > scanAt && c.argv.includes('doctor') && c.argv.includes('--json'))).toBe(true)
  await ui.unmount()
})

test('the author mode row in the Layers tab switches Claude Code attribution through kg.py author', async ($, on) => {
  const calls: Call[] = []
  stub(on, calls)
  await $.session.start({ cwd: '/p', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'refresh' })
  expect(await ui.find({ type: 'Text', text: /^author mode$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /no Claude trailer/ })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'layer-author' })).toBeDefined()
  await ui.press({ key: 'layer-author' })
  const flipped = calls.find(c => c.argv.includes('author'))
  expect(flipped).toBeDefined()
  expect(flipped?.argv.slice(-3)).toEqual(['author', 'off', '--json'])
  await ui.unmount()
})

test('without a kit in the folder the pane says so and offers to look again', async ($, on) => {
  mock.clock(on)
  mock.store(on)
  on('command.register', () => ({ value: { command: 'kit-hud' } }))
  on('fs.exists', () => ({ value: false }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  await $.session.start({ cwd: '/elsewhere', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /No project kit/ }))?.text).toContain('/elsewhere')
  expect(await ui.find({ type: 'Button', key: 'relocate' })).toBeDefined()
  await ui.unmount()
})
