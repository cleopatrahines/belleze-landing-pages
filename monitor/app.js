// Reddit monitor for DELLA and BELLEZE: view only, with a Markdown report for AI analysis.
// Data: feed.json (collector), history.json (verified mentions), threads.json (Google SERP check).

const $ = sel => document.querySelector(sel)
const params = new URLSearchParams(location.search)
const FEED = params.get('feed') || document.querySelector('meta[name=feed]').content
const RANGES = { 7: '近 7 天', 30: '近 30 天', 90: '近 90 天', all: '全部时间' }
const KINDS = ['竞品', '痛点', '求推荐']

const app = {
  brand: params.get('brand') || localStorage.getItem('brand') || 'DELLA',
  days: params.get('days') || localStorage.getItem('days') || '30',
  feed: { leads: [], health: {} }, history: [], threads: { threads: [] },
}

// ---------- helpers ----------
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const cell = s => String(s ?? '').replace(/\|/g, '\\|').replace(/\s+/g, ' ').trim()
const sub = url => (/\/r\/(\w+)\//.exec(url) || [])[1] || ''
const leadId = url => { const m = /\/comments\/([a-z0-9]+)\/(?:comment\/([a-z0-9]+)\/)?/i.exec(url); return m ? (m[2] ? 'c:' + m[2] : 'p:' + m[1]) : url }
const day = iso => (iso || '').slice(0, 10)
function ago(iso) {
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000)
  if (!iso || Number.isNaN(m)) return ''
  if (m < 60) return `${Math.max(m, 1)} 分钟前`
  if (m < 48 * 60) return `${Math.round(m / 60)} 小时前`
  return `${Math.round(m / 1440)} 天前`
}
function since() {
  return app.days === 'all' ? '' : new Date(Date.now() - Number(app.days) * 864e5).toISOString()
}

// ---------- data views ----------
function mentions() {
  const from = since()
  const rows = new Map()
  for (const h of app.history) {
    if (h.brand !== app.brand || h.created_utc < from) continue
    rows.set(leadId(h.url), { date: h.created_utc, dateKind: '发帖', url: h.url, title: h.title, note: h.summary, source: '人工核实' })
  }
  for (const l of app.feed.leads) {
    if (l.brand !== app.brand || l.lane !== 'respond' || l.first_seen < from || rows.has(leadId(l.url))) continue
    rows.set(leadId(l.url), { date: l.first_seen, dateKind: '发现', url: l.url, title: l.title, note: (l.why || []).join('，'), source: 'Google 快讯' })
  }
  return [...rows.values()].sort((a, b) => b.date.localeCompare(a.date))
}

function leads() {
  const from = since()
  return app.feed.leads.filter(l => l.brand === app.brand && l.lane !== 'respond' && l.first_seen >= from)
    .sort((a, b) => b.first_seen.localeCompare(a.first_seen))
}

function threads() {
  const best = t => Math.min(...t.queries.map(q => q.position))
  return app.threads.threads.filter(t => t.brand === app.brand)
    .sort((a, b) => best(a) - best(b) || b.queries.length - a.queries.length)
}

function problems() {
  const out = []
  const health = app.feed.health || {}
  const failing = Object.entries(health).filter(([, h]) => h.fails >= 3).map(([k]) => k)
  if (failing.length) out.push(`${failing.length} 个订阅连续 3 次读取失败：${failing.join('、')}`)
  // Only claim a silent week once the collector has watched this feed for a week.
  const feed = health[app.brand]
  const lastSeen = feed && (feed.last_raw || feed.since)
  if (lastSeen && Date.now() - Date.parse(lastSeen) > 7 * 864e5)
    out.push(`${app.brand} 品牌订阅从 ${day(lastSeen)} 起没有返回任何结果，新的品牌提及可能漏抓`)
  return out
}

function counts() {
  const m = mentions(), l = leads()
  const comments = m.filter(r => r.url.includes('/comment/')).length
  const byKind = Object.fromEntries(KINDS.map(k => [k, l.filter(x => x.kind === k).length]))
  return { m, l, comments, byKind }
}

// ---------- page ----------
function linkRow({ url, title, meta, note }) {
  return `<li><a href="${esc(url)}" target="_blank" rel="noopener noreferrer" class="title">${esc(title || url)}</a>
    <p class="meta">${esc(meta)}</p>${note ? `<p class="note">${esc(note)}</p>` : ''}</li>`
}

function render() {
  const { m, l, comments, byKind } = counts()
  const t = threads()
  const when = app.feed.checked ? `数据更新于 ${ago(app.feed.checked)}` : '还没有采集数据'
  $('#summary').textContent = `${app.brand} ${RANGES[app.days]}：品牌提及 ${m.length} 条（帖子 ${m.length - comments}，评论 ${comments}），` +
    `机会 ${l.length} 条（${KINDS.map(k => `${k} ${byKind[k]}`).join('，')}）。战场帖 ${t.length} 个。${when}。`
  const p = problems()
  $('#alert').hidden = !p.length
  $('#alert').textContent = p.join('。')
  $('#n-mentions').textContent = m.length
  $('#n-leads').textContent = l.length
  $('#n-threads').textContent = t.length

  $('#panel-mentions').innerHTML = m.length
    ? `<ul class="list">${m.map(r => linkRow({ url: r.url, title: r.title,
      meta: `r/${sub(r.url)} · ${r.url.includes('/comment/') ? '评论' : '帖子'} · ${r.dateKind} ${day(r.date)} · ${r.source}`, note: r.note })).join('')}</ul>`
    : `<p class="empty">${RANGES[app.days]}没有品牌提及。</p>`

  $('#panel-leads').innerHTML = KINDS.map(k => {
    const rows = l.filter(x => x.kind === k)
    return `<h2>${k} <span class="n">${rows.length}</span></h2>` + (rows.length
      ? `<ul class="list">${rows.map(x => linkRow({ url: x.url, title: x.title,
        meta: `r/${sub(x.url)} · 发现 ${day(x.first_seen)}`, note: (x.why || []).join('，') })).join('')}</ul>`
      : '<p class="empty">没有。</p>')
  }).join('')

  $('#panel-threads').innerHTML = `<p class="lead">在谷歌上为品牌词和购买词排名的 Reddit 帖子，${esc(app.threads.source || '')}，${esc(app.threads.checked || '')} 查询。</p>
    <div class="scroll"><table><thead><tr><th scope="col">帖子</th><th scope="col">排名的搜索词</th><th scope="col">发帖</th><th scope="col">标题里提到</th></tr></thead><tbody>` +
    t.map(x => `<tr><td><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a><br><small>r/${esc(x.subreddit)}</small></td>
      <td>${x.queries.map(q => `${esc(q.query)} <b>#${q.position}</b>${q.sitelink ? ' <small>子链接</small>' : ''}`).join('<br>')}</td>
      <td class="nowrap">约 ${esc(x.posted)}</td><td>${esc(x.title_mentions.join('、'))}</td></tr>`).join('') + '</tbody></table></div>'
}

// ---------- report ----------
function report() {
  const { m, l, comments, byKind } = counts()
  const t = threads()
  const health = Object.entries(app.feed.health || {}).filter(([k]) => k.startsWith(app.brand))
  const lines = [
    `# ${app.brand} Reddit 监控报告（${RANGES[app.days]}）`,
    '',
    `生成时间：${new Date().toISOString().slice(0, 16).replace('T', ' ')} UTC。采集更新于 ${(app.feed.checked || '').slice(0, 16).replace('T', ' ')} UTC。`,
    '',
    '## 数据口径',
    '- 品牌提及：文本里出现品牌名的 Reddit 帖子或评论。来源有两种：人工核实的历史记录（日期是发帖时间），和 Google 快讯自动抓到的（日期是被发现的时间）。',
    '- 机会：没有提到品牌、按关键词自动归类的市场讨论，分竞品、痛点、求推荐三类。自动归类可能有误，不算品牌提及。',
    '- 战场帖：在谷歌搜索品牌词和购买词时排进前 10 名的 Reddit 帖子。「标题里提到」只看标题，帖子正文和评论没有核对。发帖时间按帖子编号推算，是大概值。',
    '- Google 快讯不能覆盖 Reddit 上的全部讨论，数字只代表抓到的部分。',
    '',
    '## 概况',
    `- 品牌提及 ${m.length} 条（帖子 ${m.length - comments}，评论 ${comments}）`,
    `- 机会 ${l.length} 条：${KINDS.map(k => `${k} ${byKind[k]}`).join('，')}`,
    `- 战场帖 ${t.length} 个`,
  ]
  const p = problems()
  if (p.length) lines.push(`- 注意：${p.join('；')}`)
  if (health.length) lines.push(`- 订阅状态：${health.map(([k, h]) => `${k} ${h.ok ? '正常' : `读取失败 ${h.fails} 次`}`).join('，')}`)

  lines.push('', '## 品牌提及', '')
  if (m.length) {
    lines.push('| 日期 | 类型 | 版块 | 标题 | 摘要或原因 | 来源 | 链接 |', '|---|---|---|---|---|---|---|')
    for (const r of m) lines.push(`| ${r.dateKind} ${day(r.date)} | ${r.url.includes('/comment/') ? '评论' : '帖子'} | r/${sub(r.url)} | ${cell(r.title)} | ${cell(r.note)} | ${r.source} | ${r.url} |`)
  } else lines.push('没有。')

  for (const k of KINDS) {
    const rows = l.filter(x => x.kind === k)
    lines.push('', `## 机会：${k}`, '')
    if (!rows.length) { lines.push('没有。'); continue }
    lines.push('| 发现日期 | 版块 | 标题 | 归类原因 | 链接 |', '|---|---|---|---|---|')
    for (const x of rows) lines.push(`| ${day(x.first_seen)} | r/${sub(x.url)} | ${cell(x.title)} | ${cell((x.why || []).join('，'))} | ${x.url} |`)
  }

  lines.push('', `## 战场帖（${app.threads.checked || ''} 查询）`, '')
  if (t.length) {
    lines.push('| 帖子 | 版块 | 排名的搜索词 | 发帖（约） | 标题里提到 | 链接 |', '|---|---|---|---|---|---|')
    for (const x of t) lines.push(`| ${cell(x.title)} | r/${x.subreddit} | ${cell(x.queries.map(q => `${q.query} #${q.position}${q.sitelink ? '（子链接）' : ''}`).join('；'))} | ${x.posted} | ${x.title_mentions.join('、')} | ${x.url} |`)
  } else lines.push('没有。')
  return lines.join('\n') + '\n'
}

function toast(text) {
  const el = $('#toast')
  el.textContent = text
  el.hidden = false
  clearTimeout(toast.t)
  toast.t = setTimeout(() => { el.hidden = true }, 4000)
}

// ---------- shell ----------
function selectTab(tab, focus) {
  document.querySelectorAll('[role=tab]').forEach(t => {
    const on = t === tab
    t.setAttribute('aria-selected', on)
    t.tabIndex = on ? 0 : -1
    document.getElementById(t.id.replace('tab-', 'panel-')).hidden = !on
  })
  if (focus) tab.focus()
}

function remember() {
  localStorage.setItem('brand', app.brand)
  localStorage.setItem('days', app.days)
  const url = new URL(location)
  url.searchParams.set('brand', app.brand)
  url.searchParams.set('days', app.days)
  history.replaceState(null, '', url)
}

function bind() {
  for (const name of ['brand', 'days']) {
    document.querySelectorAll(`input[name=${name}]`).forEach(r => { r.checked = r.value === app[name] })
    $('#' + name).onchange = e => { app[name] = e.target.value; remember(); render() }
  }
  $('#tabs').onclick = e => { const t = e.target.closest('[role=tab]'); if (t) selectTab(t) }
  $('#tabs').onkeydown = e => {
    const tabs = [...document.querySelectorAll('[role=tab]')], i = tabs.indexOf(document.activeElement)
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key]
    if (next != null) { e.preventDefault(); selectTab(tabs[(next + tabs.length) % tabs.length], true) }
  }
  $('#copy').onclick = async () => {
    try { await navigator.clipboard.writeText(report()); toast('报告已复制，可以直接粘贴给 AI。') }
    catch { toast('浏览器不允许复制，请用「下载报告」。') }
  }
  $('#download').onclick = () => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([report()], { type: 'text/markdown;charset=utf-8' }))
    a.download = `reddit-${app.brand}-${new Date().toISOString().slice(0, 10)}-${app.days === 'all' ? 'all' : app.days + 'd'}.md`
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  }
}

async function load() {
  const get = (url, fallback) => fetch(url, { cache: 'no-cache' }).then(r => (r.ok ? r.json() : fallback)).catch(() => fallback)
  const [feed, history, threadData] = await Promise.all([get(FEED, null), get('./history.json', []), get('./threads.json', { threads: [] })])
  app.feed = feed?.version === 2 ? feed : { leads: [], health: {}, checked: feed?.checked }
  app.history = history
  app.threads = threadData
  render()
}

bind()
load()
