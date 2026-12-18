'use strict'

const el = id => document.getElementById(id)
const remote = 'https://raw.githubusercontent.com/cleopatrahines/belleze-landing-pages/monitor-data/feed.json'
const alternateHistory = 'https://raw.githubusercontent.com/cleopatrahines/belleze-landing-pages/main/monitor/history.json'
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  hourCycle: 'h23', timeZone: 'Asia/Singapore'
})
const labels = {all: '全部', post: '帖子', comment: '评论'}
const brands = {all: '全部品牌', DELLA: 'DELLA', BELLEZE: 'BELLEZE'}
const size = 6
let historyRows = [], discoveries = [], checked = null
let brand = 'all', type = 'all', page = 0

function node(tag, text, cls) {
  const n = document.createElement(tag)
  if (text) n.textContent = text
  if (cls) n.className = cls
  return n
}

function parse(row) {
  const match = /^https:\/\/www\.reddit\.com\/r\/(\w+)\/comments\/([a-z0-9]+)\/(?:comment\/([a-z0-9]+)\/)?$/i.exec(row.url)
  const time = Date.parse(row.created_utc || row.discovered)
  if (!match || !Number.isFinite(time) || !['DELLA', 'BELLEZE'].includes(row.brand)) return null
  const [, sub, thread, comment] = match
  const kind = comment ? 'comment' : 'post'
  return {
    brand: row.brand, url: row.url, sub, thread, kind, time,
    key: [row.brand, kind, comment || thread].join('/'),
    topic: row.topic, alert: Boolean(row.discovered),
    title: row.title || row.brand + ' · ' + row.topic + '相关' + labels[kind]
  }
}

function total(label, value, rows) {
  const btn = node('button', '', 'metric')
  btn.dataset.brand = value
  btn.setAttribute('aria-pressed', String(value === brand))
  const postCount = rows.filter(x => x.kind === 'post').length
  btn.append(node('span', label), node('strong', String(rows.length)),
    node('small', '帖子 ' + postCount + ' · 评论 ' + (rows.length - postCount)))
  btn.onclick = () => { brand = value; reset() }
  return btn
}

function makeRow(row) {
  const link = node('a', '', 'entry')
  link.href = row.url
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  const title = node('div', '', 'title')
  const meta = node('div', '', 'meta')
  meta.append(node('b', row.brand, row.brand), node('span', 'r/' + row.sub),
    node('span', row.topic))
  if (row.alert) meta.append(node('span', '快讯'))
  title.append(node('span', row.title), meta)
  const date = node('time', dateFormat.format(row.time))
  date.dateTime = new Date(row.time).toISOString()
  date.title = row.alert ? '快讯首次发现时间' : '原文发布时间'
  const icon = node('span', '↗', 'arrow')
  icon.setAttribute('aria-hidden', 'true')
  link.append(node('span', labels[row.kind], 'kind ' + row.kind), title, date, icon)
  return link
}

function render() {
  if (!historyRows.length && !discoveries.length) {
    el('totals').replaceChildren()
    el('rows').replaceChildren(node('div', '历史索引暂不可用，请稍后刷新。', 'empty'))
    el('range').textContent = '数据未加载'
    return
  }
  const now = Date.now()
  const start = now - Number(el('days').value) * 86400000
  const unique = new Map()
  for (const row of [...discoveries, ...historyRows]) {
    if (row && row.time >= start && row.time <= now) unique.set(row.key, row)
  }
  const all = [...unique.values()].sort((a, b) => b.time - a.time)
  const forBrand = name => name === 'all' ? all : all.filter(x => x.brand === name)
  const focused = document.activeElement?.dataset.brand
  el('totals').replaceChildren(...Object.entries(brands).map(([value, label]) => total(label, value, forBrand(value))))
  if (focused) el('totals').querySelector('[data-brand="' + focused + '"]')?.focus({preventScroll:true})
  const term = el('search').value.trim().toLowerCase()
  const topic = el('topic').value
  const group = forBrand(brand).filter(row => (!topic || row.topic === topic) &&
    [row.title, row.brand, 'r/' + row.sub, row.topic].join(' ').toLowerCase().includes(term))
  const withType = key => key === 'all' ? group : group.filter(row => row.kind === key)
  for (const btn of el('types').children) {
    const key = btn.dataset.type
    btn.setAttribute('aria-pressed', String(type === key))
    btn.textContent = labels[key] + ' ' + withType(key).length
  }
  const matches = withType(type)
  page = Math.max(0, Math.min(page, Math.ceil(matches.length / size) - 1))
  const offset = page * size
  const slice = matches.slice(offset, offset + size)
  el('rows').replaceChildren(...slice.map(makeRow))
  if (!slice.length) {
    const message = !forBrand(brand).length
      ? (brand === 'all' ? '' : brand + ' · ') + '所选时段未检索到相关记录，不代表没有讨论。'
      : '没有符合筛选条件的记录，请调整类型、话题或搜索词。'
    const empty = node('div', message, 'empty')
    if (!forBrand(brand).length && el('days').value !== '365') {
      const count = [...new Map([...discoveries, ...historyRows].filter(r => r && r.time <= now &&
        r.time >= now - 365 * 86400000 && (brand === 'all' || r.brand === brand)).map(r => [r.key, r])).values()].length
      if (count) {
        const more = node('button', '查看近一年 ' + count + ' 条')
        more.onclick = () => {
          el('days').value = '365'
          type = 'all'
          el('topic').value = el('search').value = ''
          el('days').onchange()
        }
        empty.append(more)
      }
    }
    el('rows').append(empty)
  }
  el('range').textContent = (matches.length ? (offset + 1) + '–' + (offset + slice.length) + ' / ' : '') +
    matches.length + ' 条 · ' + new Set(matches.map(r => r.thread)).size + ' 个讨论串'
  el('prev').disabled = !page
  el('next').disabled = offset + size >= matches.length
}

function reset() { page = 0; render() }
const presets = new Set(['1','7','30','90','365'])
function readRange() {
  const value = new URLSearchParams(location.search).get('days')
  el('days').value = presets.has(value) ? value : '30'
}
readRange()
el('days').onchange = () => {
  const url = new URL(location.href)
  url.searchParams.set('days', el('days').value)
  window.history.replaceState(null, '', url)
  reset()
}
el('topic').onchange = el('search').oninput = reset
for (const btn of el('types').children) btn.onclick = () => { type = btn.dataset.type; reset() }
function turn(step) {
  page += step
  render()
  if (document.querySelector('.toolbar').getBoundingClientRect().top < 0) {
    document.querySelector('.toolbar').scrollIntoView()
  }
}
el('prev').onclick = () => turn(-1)
el('next').onclick = () => turn(1)

async function read(url) {
  const response = await fetch(url, {credentials:'omit', cache:'no-store', signal:AbortSignal.timeout(12000)})
  if (!response.ok) throw Error('Unavailable')
  return response.json()
}

async function historyIndex() {
  let records
  try {
    records = await read('./history.json')
  } catch {
    records = await read(alternateHistory)
  }
  if (!Array.isArray(records) || !records.length) throw Error('Missing review data')
  return records.map(parse).filter(Boolean)
}

function showData() {
  const selected = el('topic').value
  const topics = [...new Set([...historyRows, ...discoveries].filter(Boolean).map(x => x.topic))]
  el('topic').replaceChildren(new Option('全部话题', ''), ...topics.map(x => new Option(x, x)))
  if (topics.includes(selected)) el('topic').value = selected
  render()
}

async function update() {
  if (el('reload').disabled) return
  el('reload').disabled = true
  const status = el('health')
  status.textContent = '正在检查更新…'
  const errors = []
  const pending = read(remote).then(data => {
    if (!Number.isFinite(Date.parse(data.checked))) throw Error()
    discoveries = data.rows.map(parse)
    checked = Date.parse(data.checked)
  }).catch(() => errors.push('快讯更新暂不可用'))
  try {
    historyRows = await historyIndex()
    showData()
  } catch {
    errors.push(historyRows.length ? '历史更新失败，保留上次结果' : '历史索引加载失败')
  }
  await pending
  showData()
  if (checked && Date.now() - checked > 3 * 3600000) errors.push('更新延迟')
  status.className = errors.length ? 'warn' : ''
  status.textContent = [...errors, checked && '快讯检查 ' + dateFormat.format(checked) + '（新加坡）',
    '计划每 30 分钟更新'].filter(Boolean).join(' · ')
  el('reload').disabled = false
}

el('reload').onclick = update
update()
setInterval(update, 600000)
