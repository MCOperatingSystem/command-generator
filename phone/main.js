// SPDX-License-Identifier: GPL-3.0-or-later
import { h, fill, icon, phone, keep, go, home, screen, tabs, sheet, confirm, toast, ib, button, card, pad, head, row, toggle,
  segment, chip, field, input, search, stepper, picker, choose, empty } from './kit/kit.js'

let game                                   // what start() told about the chosen version
const lists = new Map()
const nice = s => { s = s.replace('minecraft:', '').replace(/_/g, ' '); return s.charAt(0).toUpperCase() + s.slice(1) }
async function ids(name) {
  const key = game.version + '/' + name
  if (!lists.has(key)) lists.set(key, await phone.call('ids', { version: game.version, name }))
  return lists.get(key)
}
const ICONS = { give: 'redeem', summon: 'pets', tp: 'my_location', effect: 'science', enchant: 'bolt', gamemode: 'stadia_controller', time: 'schedule', weather: 'cloud_download',
  setblock: 'deployed_code', fill: 'grid_view', clone: 'content_copy', tellraw: 'edit', title: 'article', kill: 'delete', xp: 'star', gamerule: 'tune', execute: 'terminal',
  particle: 'air', playsound: 'volume_up', scoreboard: 'list', team: 'group', attribute: 'bolt', item: 'swords', locate: 'explore', spawnpoint: 'location_on', difficulty: 'swords', clear: 'remove' }
Object.assign(ICONS, { give: 'add', summon: 'extension', weather: 'water_drop' })

// ---------------------------------------------------------------- the two main screens

const bottom = now => tabs([['Commands', 'terminal', commands], ['Copied', 'history', copied]], now)

function commands() {
  const list = h('div.gap')
  const about = c => (game.commands.find(x => x[0] === c) || [])[1]
  const line = c => row({ icon: ICONS[c] || 'terminal', name: '/' + c, about: about(c), end: null, onclick: () => command(c) })
  const show = q => {
    q = q.trim().toLowerCase().replace(/^\//, '')
    if (!q) return fill(list, head('Popular'), card(game.popular.map(line)), head('All commands'), card(game.commands.map(c => line(c[0]))))
    const found = game.commands.filter(c => c[0].toLowerCase().includes(q)).concat(game.commands.filter(c => !c[0].toLowerCase().includes(q) && c[1].toLowerCase().includes(q)))
    fill(list, found.length ? card(found.map(c => line(c[0]))) : empty('search', 'No command like that', 'Try a word like “time” or “items”.'))
  }
  show('')
  const version = h('button.chip', { 'aria-label': 'Minecraft version', onclick: async () => {
    const v = await choose('Which Minecraft do you play?', game.versions.map(v => [v, 'Minecraft ' + v]), game.version, { search: false })
    if (v && v !== game.version) { await load(v); commands() }
  } }, game.version, icon('keyboard_arrow_down'))
  home(screen({ title: 'Commands', big: true, actions: h('div', { style: { paddingRight: '8px' } }, version), tabs: bottom('Commands') },
    search('What should it do?', show), list))
}

function copied() {
  const list = keep.get('copied', [])
  const s = screen({ title: 'Copied', big: true, tabs: bottom('Copied'), actions: list.length ? ib('delete', 'Empty the list', async () => {
    if (await confirm('Empty the list?', 'The commands you copied before are forgotten.', 'Empty', { danger: true })) { keep.set('copied', []); copied() }
  }) : null }, list.length
    ? card(list.map(c => h('button.row', { onclick: () => phone.copy(c) }, h('div.mid', h('div.mono.clip', c)), icon('content_copy'))))
    : empty('history', 'Nothing here yet', 'Commands you copy show up here, so you can copy them again.'))
  home(s)
}

// ---------------------------------------------------------------- one command

async function command(name) {
  let choices = [], values = [], text = '', turn = 0
  const form = h('div.gap')
  const out = h('div.mono.command.copyable'), note = h('div.dim')
  const forBlock = keep.get('block', false)
  let block = forBlock
  const full = () => (block ? '' : '/') + text
  const copy = button('Copy', () => {
    phone.copy(full(), full().length > game.limit ? 'Copied. Paste it into a command block.' : 'Copied. Paste it into the chat.')
    keep.set('copied', [full(), ...keep.get('copied', []).filter(c => c !== full())].slice(0, 50))
  }, { icon: 'content_copy' })
  const s = screen({ title: '/' + name, actions: ib('share', 'Share', () => phone.share(full())),
    foot: h('div.gap', out, note, h('div.buttons', segment([[false, 'Chat'], [true, 'Command block']], block, v => { block = v; keep.set('block', v); show() }), copy)) }, form)

  let missing = []
  const show = () => {
    fill(out, full())
    const long = full().length > game.limit && !block
    fill(note, missing.length ? 'Still to fill in: ' + missing.join(', ') : long ? `Too long for the chat (${full().length} of ${game.limit} characters). Use a command block.` : '')
    note.style.display = note.textContent ? '' : 'none'
    note.style.color = missing.length || long ? 'var(--warn)' : ''
  }
  const write = async () => {
    const now = ++turn
    const r = await phone.call('write', { version: game.version, command: name, choices, values })
    if (now !== turn) return
    text = r.text; missing = r.missing
    show()
  }
  const build = async () => {
    const list = await phone.call('steps', { version: game.version, command: name, choices })
    choices = list.map(x => x.picked === null ? '(stop here)' : x.picked)
    const change = (i, picked) => { choices = choices.slice(0, i); choices[i] = picked; values = values.slice(0, i); build() }
    const about = (game.commands.find(x => x[0] === name) || [])[1]
    fill(form, about && h('div.dim', { style: { padding: '0 4px' } }, about), list.map((x, i) => {
      const parts = []
      const words = x.options.map(([n, label, word]) => [n, word ? nice(label) : label, null])
      if (x.picked === null) {        // it could end here: offer the rest without making it look needed
        const add = n => { change(i, n); setTimeout(() => form.lastChild.scrollIntoView({ behavior: 'smooth', block: 'start' }), 250) }
        return words.length <= 3
          ? h('div.chips', words.map(([n, label]) => chip(label, false, () => add(n), 'add')))
          : h('div.chips', chip('Add more', false, async () => { const n = await choose('Add', words); if (n !== undefined) add(n) }, 'add'))
      }
      if (x.options.length > 1) parts.push(words.length <= 3 && words.every(w => w[1].length < 14)
        ? segment(words, x.picked, n => change(i, n)) : picker(i ? 'What next?' : 'What kind?', words, x.picked, n => change(i, n)))
      if (x.editor) parts.push(editor(x.editor, values[i], v => { values[i] = v; write() }, () => named(list, i)))
      if (!parts.length) return null
      const optional = x.stop && ib('close', 'Leave this out', () => change(i, '(stop here)'))
      const label = x.editor ? x.editor.label : nice(name)
      return h('div.card.pad.gap', h('div.label', h('div.title', label), optional), parts)
    }))
    await write()
  }
  const named = (list, i) => { for (let j = i - 1; j >= 0; j--) if (list[j].picked === 'entity') return values[j] === undefined ? list[j].editor.start : values[j] }
  go(s)
  await build()
}

// ---------------------------------------------------------------- inputs

/** A field that picks from one of the game's lists. */
function idPicker(title, list, value, change, { none, own } = {}) {
  const text = h('div', value ? nice(value) : none || 'Choose')
  return h('button.input.pick', { onclick: async () => {
    const all = (await ids(list)).map(i => [i, nice(i)])
    const v = await choose(title, none ? [['', none], ...all] : all, value || '', { own, search: true })
    if (v !== undefined) { value = v; text.textContent = v ? nice(v) : none; change(v) }
  } }, text, icon('keyboard_arrow_down'))
}

/** Parts of an advanced editor that open with a tap. */
function more(label, make) {
  const box = h('div.gap')
  const b = h('button.button.tonal.wide', { onclick: () => { b.remove(); fill(box, make()) } }, icon('tune'), label)
  return [b, box]
}

const EDITORS = {
  who(e, v, change) {
    v = { base: '@p', player: '', filters: {}, ...v }
    const f = v.filters
    const set = () => change(v)
    const bases = [['@p', 'Nearest player'], ['@s', 'Yourself'], ['@a', 'All players'], ['@r', 'Random player'], ['', 'A player by name']]
    if (!e.players) bases.push(['@e', 'All mobs and things'], ...(game.features.selector_n ? [['@n', 'Nearest mob or thing']] : []))
    if (e.scores) bases.push(['*', 'Everyone with a score'])
    const box = h('div.gap')
    const show = () => {
      if (v.base === '') return fill(box, input(v.player, t => { v.player = t; set() }, { placeholder: 'Player name' }))
      if (v.base === '*') return fill(box)
      fill(box, more('Only some of them', () => [
        !e.players && field('Kind', idPicker('Kind', 'entity_type', f.type, t => { f.type = t; set() }, { none: 'Any' })),
        field('Distance in blocks', range(f.distance, t => { f.distance = t; set() })),
        field('At most', stepper(f.limit || 0, t => { f.limit = t; set() }, { min: 0, max: 100000, none: 'No limit' })),
        field('Sorted by', picker('Sorted by', [['', 'Doesn’t matter'], ['nearest', 'Nearest'], ['furthest', 'Furthest'], ['random', 'Random'], ['arbitrary', 'Oldest first']], f.sort || '', t => { f.sort = t; set() })),
        field('Game mode', picker('Game mode', [['', 'Any'], ...['survival', 'creative', 'adventure', 'spectator'].flatMap(m => [[m, nice(m)], ['!' + m, 'Not ' + m]])], f.gamemode || '', t => { f.gamemode = t; set() })),
        ...[['name', 'Named', ''], ['tag', 'Has tag', ''], ['team', 'On team', '']].map(([k, l, p]) => field(l, input(f[k], t => { f[k] = t; set() }, { placeholder: p }))),
        field('XP level', range(f.level, t => { f.level = t; set() })),
        ...[['scores', 'Scores', 'kills=1..'], ['nbt', 'NBT', 'OnGround:1b'], ['predicate', 'Predicate', '']].map(([k, l, p]) => field(l, input(f[k], t => { f[k] = t; set() }, { placeholder: p }))),
      ]))
    }
    show()
    return [picker('Who?', bases, v.base, b => { v.base = b; show(); set() }), box]
  },
  number: (e, v, change) => stepper(v === undefined ? e.start : v, change, { min: e.min, max: e.max }),
  choice(e, v, change) {
    const options = e.options.map(o => [o, /^[a-z_]+$/.test(o) && !e.own ? nice(o) : o])
    v = v === undefined ? e.options[0] : v
    return options.length <= 4 && !e.own && options.every(o => o[1].length < 11) ? segment(options, v, change) : picker(e.label, options, v, change, { own: e.own })
  },
  id: (e, v, change) => idPicker(e.label, e.list, v === undefined ? e.start : v, change, { own: true }),
  line: (e, v, change) => input(v, change, { placeholder: e.hint }),
  hex: (e, v, change) => color(v || 'FFFFFF', change),
  time(e, v, change) {
    v = { n: Math.max(e.min, 1), unit: 's', ...v }
    return [stepper(v.n, n => { v.n = n; change(v) }, { min: e.min, max: 1e7 }), segment([['s', 'Seconds'], ['t', 'Ticks'], ['d', 'Days']], v.unit, u => { v.unit = u; change(v) })]
  },
  range: (e, v, change) => range(v, change),
  place(e, v, change) {
    v = { mode: '~', at: e.axes.map(() => ''), ...v }
    const hint = h('div.dim')
    const say = () => { hint.textContent = v.mode === '~' ? 'Blocks from where it runs. Empty is right there.' : v.mode === '^' ? 'Left, up and forward from where they look.' : 'The numbers F3 shows.' }
    say()
    return [segment([['~', 'From here'], ['', 'Exact'], ...(e.local ? [['^', 'By view']] : [])], v.mode, m => { v.mode = m; say(); change(v) }),
      h('div.buttons', e.axes.map((a, i) => field(a, input(v.at[i], t => { v.at[i] = t.replace(',', '.').replace(/[^0-9.-]/g, ''); change(v) }, { placeholder: '0', inputMode: 'text' })))), hint]
  },
  text: (e, v, change) => text(v || [{ text: 'Hello!' }], change),
  block(e, v, change) {
    v = { id: 'stone', states: {}, nbt: '', ...v }
    const box = h('div.gap')
    const show = async () => {
      const states = await phone.call('states', { version: game.version, block: v.id })
      const names = Object.keys(states)
      fill(box, more('Customise', () => [
        ...names.map(k => field(nice(k), picker(nice(k), [['', 'Usual'], ...states[k].map(s => [s, nice(s)])], v.states[k] || '', s => { v.states[k] = s; change(v) }))),
        field('NBT (advanced)', input(v.nbt, t => { v.nbt = t; change(v) }, { placeholder: 'Items:[…]' })),
      ]))
    }
    show()
    return [idPicker('Block', 'block', v.id, id => { v.id = id; v.states = {}; show(); change(v) }, { own: e.tags }), box]
  },
  item(e, v, change) {
    v = { id: 'diamond_sword', name: [], lore: [], enchantments: [], ...v }
    const set = () => change(v)
    if (e.plain) return idPicker('Item', 'item', v.id, id => { v.id = id; set() }, { own: true })
    const potion = h('div')
    const showPotion = () => fill(potion, /potion|tipped_arrow/.test(v.id) && field('Potion', idPicker('Potion', 'potion', v.potion, p => { v.potion = p; set() }, { none: 'Plain water' })))
    showPotion()
    return [idPicker('Item', 'item', v.id, id => { v.id = id; showPotion(); set() }), potion, more('Customise', () => [
      field('Name', text(v.name, p => { v.name = p; set() }, 'Its usual name')),
      several('Enchantments', v.enchantments, set, 'Add an enchantment', () => ({ id: 'sharpness', level: 1 }), (x, ch) => [
        idPicker('Enchantment', 'enchantment', x.id, i => { x.id = i; ch() }), field('Level', stepper(x.level, l => { x.level = l; ch() }, { min: 1, max: 255 }))]),
      several('Lines under the name', v.lore, set, 'Add a line', () => ({ text: '' }), (x, ch) => styled(x, ch, 'Text')),
      card(toggle('Unbreakable', v.unbreakable, on => { v.unbreakable = on; set() })),
      game.features.components && field('Enchanted shine', segment([['usual', 'Usual'], [true, 'Always'], [false, 'Never']], v.glint == null ? 'usual' : v.glint, g => { v.glint = g === 'usual' ? null : g; set() })),
      field('Leather colour', color(v.dye, c => { v.dye = c; set() }, true)),
      field('Damage taken', stepper(v.damage || 0, n => { v.damage = n; set() }, { min: 0, max: 100000 })),
      game.features.components && field('Stacks up to', stepper(v.stack || 0, n => { v.stack = n; set() }, { min: 0, max: 99, none: 'Usual' })),
      field('Custom model data', stepper(v.model || 0, n => { v.model = n; set() }, { min: 0, max: 2147483647, none: 'None' })),
      field('Extra (advanced)', input(v.extra, t => { v.extra = t; set() }, { placeholder: game.features.components ? 'rarity=epic' : 'HideFlags:1' })),
    ])]
  },
  entity(e, v, change) {
    v = { name: [], flags: [], gear: {}, effects: [], attributes: [], ...v }
    const set = () => change(v)
    const flag = (k, label) => toggle(label, v.flags.includes(k), on => { v.flags = v.flags.filter(f => f !== k).concat(on ? [k] : []); set() })
    return [
      field('Name', text(v.name, p => { v.name = p; set() }, 'No name')),
      h('div.flat', toggle('Always show the name', v.nameVisible, on => { v.nameVisible = on; set() }), toggle('Baby', v.baby, on => { v.baby = on; set() }),
        flag('NoAI', 'Stands still'), flag('Silent', 'Silent'), flag('Invulnerable', 'Can’t be hurt'), flag('Glowing', 'Glowing outline'), flag('NoGravity', 'Floats'), flag('PersistenceRequired', 'Never despawns')),
      field('Health', stepper(v.health || 0, n => { v.health = n; set() }, { min: 0, max: 1024, none: 'Usual' })),
      field('Riding on top', idPicker('Riding on top', 'summon', v.passenger, i => { v.passenger = i; set() }, { none: 'Nothing' })),
      several('Effects', v.effects, set, 'Add an effect', () => ({ id: 'speed', level: 1, seconds: 30 }), (x, ch) => [
        idPicker('Effect', 'mob_effect', x.id, i => { x.id = i; ch() }),
        h('div.buttons', field('Level', stepper(x.level, l => { x.level = l; ch() }, { min: 1, max: 256 })), field('Seconds', stepper(x.seconds, l => { x.seconds = l; ch() }, { min: -1, max: 1000000, none: '∞' }))),
        h('div.flat', toggle('Hide particles', x.hide, on => { x.hide = on; ch() }))]),
      more('Gear and more', () => [
        ...[['mainhand', 'Main hand'], ['offhand', 'Other hand'], ['head', 'Head'], ['chest', 'Chest'], ['legs', 'Legs'], ['feet', 'Feet']].map(([k, l]) =>
          field(l, idPicker(l, 'item', v.gear[k], i => { v.gear[k] = i; set() }, { none: 'Nothing' }))),
        several('Attributes', v.attributes, set, 'Add an attribute', () => ({ id: game.features.attribute_ids ? 'max_health' : 'generic.max_health', value: 40 }), (x, ch) => [
          idPicker('Attribute', 'attribute', x.id, i => { x.id = i; ch() }), stepper(x.value, n => { x.value = n; ch() }, { min: -1e6, max: 1e6 })]),
        field('On fire (ticks)', stepper(v.fire || 0, n => { v.fire = n; set() }, { min: 0, max: 32767 })),
        field('Tags', input(v.tags, t => { v.tags = t; set() }, { placeholder: 'boss, arena' })),
        field('Extra NBT (advanced)', input(v.extra, t => { v.extra = t; set() }, { placeholder: 'Size:5' })),
      ])]
  },
}
const editor = (e, v, change) => h('div.gap', EDITORS[e.kind](e, v, change))

function range(v, change) {
  v = { from: '', to: '', ...v }
  const one = k => input(v[k], t => { v[k] = t.replace(',', '.').replace(/[^0-9.-]/g, ''); change(v) }, { inputMode: 'text', placeholder: k })
  return h('div.range', one('from'), 'to', one('to'))
}

/** A list the person can add to and take from. */
function several(title, list, change, add, make, draw) {
  const box = h('div.gap')
  const show = () => fill(box, list.map((x, i) => h('div.inner.gap', h('div.label', h('div', { style: { fontWeight: 500 } }, title.replace(/s$/, '') + (list.length > 1 ? ' ' + (i + 1) : '')),
    ib('close', 'Remove', () => { list.splice(i, 1); show(); change() })), draw(x, change))), button(add, () => { list.push(make()); show(); change() }, { kind: 'tonal small wide', icon: 'add' }))
  show()
  return h('div.field', h('span', title), box)
}

const HEX = { black: '#000', dark_blue: '#00a', dark_green: '#0a0', dark_aqua: '#0aa', dark_red: '#a00', dark_purple: '#a0a', gold: '#fa0', gray: '#aaa', dark_gray: '#555', blue: '#55f', green: '#5f5', aqua: '#5ff', red: '#f55', light_purple: '#f5f', yellow: '#ff5', white: '#fff' }
function dots(value, change) {
  const box = h('div.dots')
  const own = h('input', { type: 'color', value: /^#/.test(value || '') ? value : '#ff8800', oninput: e => { value = e.target.value; show(); change(value) } })
  const show = () => fill(box, h('button.dot.none', { 'aria-label': 'No colour', class: !value ? 'on' : '', onclick: () => { value = ''; show(); change('') } }, icon('close')),
    game.colors.map(c => h('button.dot', { 'aria-label': nice(c), class: value === c ? 'on' : '', style: { background: HEX[c] }, onclick: () => { value = c; show(); change(c) } })),
    game.features.hex_colors && h('label.dot.own', { class: /^#/.test(value || '') ? 'on' : '', style: /^#/.test(value || '') ? { background: value } : {} }, /^#/.test(value || '') ? null : icon('palette'), own))
  show()
  return box
}
function styled(x, change, hint) {
  const styles = [['bold', 'B', 'Bold'], ['italic', 'I', 'Italic'], ['underlined', 'U', 'Underlined'], ['strikethrough', 'S', 'Crossed out'], ['obfuscated', '?', 'Scrambled']]
  return [input(x.text, t => { x.text = t; change() }, { placeholder: hint, autocapitalize: 'sentences' }), dots(x.color, c => { x.color = c; change() }),
    h('div.styles', styles.map(([k, l, label]) => h('button', { 'aria-label': label, class: k + (x[k] ? ' on' : ''), onclick: e => { x[k] = !x[k]; e.currentTarget.classList.toggle('on', x[k]); change() } }, l)))]
}
/** Coloured, styled text made of parts. */
function text(parts, change, hint = 'Text') {
  if (!parts.length) parts.push({ text: '' })
  const box = h('div.gap')
  const show = () => fill(box, parts.map((p, i) => h('div.gap', { class: parts.length > 1 ? 'inner' : '' },
    parts.length > 1 && h('div.label', h('div', { style: { fontWeight: 500 } }, 'Part ' + (i + 1)), ib('close', 'Remove', () => { parts.splice(i, 1); show(); change(parts) })),
    styled(p, () => change(parts), hint))), button('Add a part in another style', () => { parts.push({ text: '' }); show(); change(parts) }, { kind: 'plain small', icon: 'add' }))
  show()
  return box
}
function color(value, change, none) {
  const label = h('div', value ? '#' + value : 'No colour'), dot = h('span.dot', { style: { background: value ? '#' + value : 'none' } })
  const own = h('input', { type: 'color', value: '#' + (value || 'A06540'), oninput: e => { value = e.target.value.slice(1).toUpperCase(); label.textContent = '#' + value; dot.style.background = '#' + value; change(value) } })
  return h('div.input.pick', h('label', { style: { display: 'flex', gap: '12px', alignItems: 'center', flex: 1, position: 'relative' } }, dot, label, own),
    none && ib('close', 'No colour', () => { label.textContent = 'No colour'; dot.style.background = 'none'; change(null) }))
}

// ----------------------------------------------------------------

async function load(version) {
  game = await phone.call('start', { version })
  keep.set('version', game.version)
}
export const started = load(keep.get('version', null)).then(commands)
