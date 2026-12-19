// Reddit monitor: inbox, decision-thread map and weekly report for DELLA and BELLEZE.
// Data: feed.json (collector), history.json (verified mentions), state API (shared triage).

const $ = (sel, root = document) => root.querySelector(sel)
const meta = name => document.querySelector(`meta[name="${name}"]`)?.content || ''
const params = new URLSearchParams(location.search)
const FEED = params.get('feed') || meta('feed')
const API = (params.get('api') || meta('state-api')).replace(/\/$/, '')
const KINDS = { 品牌提及: '品牌提及', 竞品: '竞品', 痛点: '痛点', 求推荐: '求推荐' }
const MENTION = [['unk', '未核对'], ['none', '没提'], ['yes', '提到'], ['pos', '正面'], ['neu', '中性'], ['neg', '负面']]
const SNOOZE_DAYS = 3

const app = {
  brand: params.get('brand') || localStorage.getItem('brand') || 'DELLA',
  filter: 'open',
  feed: null, history: [], state: { leads: {}, rules: [] }, map: null, weekly: null,
  me: JSON.parse(localStorage.getItem('team') || 'null'),
  stateOk: false, undo: null, focus: null,
}

// ---------- helpers ----------
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const sub = url => (/\/r\/(\w+)\//.exec(url) || [])[1] || ''
function ago(iso) {
  if (!iso) return ''
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000)
  if (m < 60) return `${Math.max(m, 1)} 分钟前`
  if (m < 48 * 60) return `${Math.round(m / 60)} 小时前`
  if (m < 60 * 24 * 60) return `${Math.round(m / 1440)} 天前`
  return iso.slice(0, 7)
}
function isoWeek(date) {
  const d = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()))
  d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7))
  const start = new Date(Date.UTC(d.getUTCFullYear(), 0, 1))
  return `${d.getUTCFullYear()}-W${String(Math.ceil(((d - start) / 86400000 + 1) / 7)).padStart(2, '0')}`
}
const leadId = url => { const m = /\/comments\/([a-z0-9]+)\/(?:comment\/([a-z0-9]+)\/)?/i.exec(url); return m ? (m[2] ? 'comment:' + m[2] : 'post:' + m[1]) : url }

async function api(path, body, method) {
  if (!API) throw new Error('共享状态接口还没配置')
  const headers = { 'Content-Type': 'application/json' }
  if (app.me) Object.assign(headers, { 'X-Team-Code': app.me.code, 'X-Team-Name': encodeURIComponent(app.me.name) })
  const res = await fetch(API + path, { method: method || (body ? 'POST' : 'GET'), headers, body: body && JSON.stringify(body) })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error === 'Team code required' ? '口令不对或已失效，请重新登录' : (data.error || `接口出错 ${res.status}`))
  return data
}

function toast(html, actions = []) {
  const el = $('#toast')
  el.innerHTML = `<span>${html}</span>` + actions.map((a, i) => `<button type="button" data-i="${i}" class="link">${esc(a.label)}</button>`).join('')
  el.hidden = false
  el.onclick = e => { const a = actions[e.target.dataset.i]; if (a) { a.run(); el.hidden = true } }
  clearTimeout(toast.t)
  toast.t = setTimeout(() => { el.hidden = true }, 8000)
}

// ---------- data ----------
function statusOf(id) {
  const s = app.state.leads[id]
  if (!s) return 'new'
  if (s.status === 'snoozed' && Date.parse(s.snooze_until) <= Date.now()) return 'new'
  return s.status
}

function leadsFor(brand) {
  const leads = (app.feed?.leads || []).filter(l => l.brand === brand)
  return leads.sort((a, b) => (a.lane === b.lane ? b.first_seen.localeCompare(a.first_seen) : a.lane === 'respond' ? -1 : 1))
}

async function loadState(incremental) {
  if (!API) { app.stateOk = false; return false }
  try {
    const stamp = new Date(Date.now() - 2000).toISOString()
    const data = await api('/api/state' + (incremental && app.synced ? `?since=${encodeURIComponent(app.synced)}` : ''))
    const changed = Object.keys(data.leads).length > 0 || JSON.stringify(data.rules) !== JSON.stringify(app.state.rules)
    app.state = { leads: incremental ? { ...app.state.leads, ...data.leads } : data.leads, rules: data.rules }
    app.synced = stamp; app.stateOk = true
    return changed
  } catch { app.stateOk = false; return false }
}
async function loadMap() {
  if (!API) return
  try { app.map = await api(`/api/battlefield?brand=${app.brand}`) } catch { app.map = null }
}
async function loadWeekly() {
  if (!API) return
  try { app.weekly = await api(`/api/weekly?brand=${app.brand}`) } catch { app.weekly = null }
}

async function load() {
  const [feed, history] = await Promise.all([
    fetch(FEED, { cache: 'no-cache' }).then(r => r.ok ? r.json() : null).catch(() => null),
    fetch('./history.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : []).catch(() => []),
    loadState(),
  ])
  app.feed = feed?.version === 2 ? feed : { leads: [], health: {}, checked: feed?.checked }
  app.history = history
  render()
  await Promise.all([loadMap(), loadWeekly()])
  renderMap(); renderWeek(); renderSummary()
}

// ---------- summary + alerts ----------
function renderSummary() {
  const leads = leadsFor(app.brand)
  const open = leads.filter(l => statusOf(l.id) === 'new')
  const respond = open.filter(l => l.lane === 'respond').length
  const opp = open.length - respond
  const when = app.feed?.checked ? `数据更新于 ${ago(app.feed.checked)}` : '还没有采集数据'
  const parts = [respond ? `${respond} 条品牌提及待回应` : '没有待回应的品牌提及', opp ? `${opp} 条机会待看` : '没有待看的机会']
  if (app.map) parts.push(`战场 ${app.map.coverage.total} 帖，已核对 ${app.map.coverage.checked} 帖`)
  $('#summary').textContent = `${app.brand}：${parts.join('，')}。${when}。`
  $('#n-inbox').textContent = open.length ? String(open.length) : ''

  const problems = []
  const health = app.feed?.health || {}
  const failing = Object.entries(health).filter(([, h]) => h.fails >= 3).map(([k]) => k)
  if (failing.length) problems.push(`${failing.length} 个订阅连续 3 次读取失败：${failing.join('、')}`)
  const brandFeed = health[app.brand]
  // Only claim a silent week once the collector has watched this feed for a week.
  const lastSeen = brandFeed && (brandFeed.last_raw || brandFeed.since)
  if (lastSeen && Date.now() - Date.parse(lastSeen) > 7 * 864e5)
    problems.push(`${app.brand} 品牌订阅从 ${lastSeen.slice(0, 10)} 起没有返回任何结果，品牌提及可能漏抓，请用 Reddit Pro 对账`)
  if (API && !app.stateOk) problems.push('共享状态读不到，处理结果暂时不会同步')
  $('#alert').hidden = !problems.length
  $('#alert').textContent = problems.join('。')
}

// ---------- inbox ----------
function leadRow(l, i) {
  const st = statusOf(l.id)
  const s = app.state.leads[l.id]
  const done = st !== 'new'
  const meta = [`r/${sub(l.url)}`, ago(l.first_seen)]
  if (s?.owner) meta.push(`转交 ${esc(s.owner)}`)
  if (done && s) meta.push(`${({ done: '已处理', irrelevant: '不相关', forwarded: '已转交', snoozed: '稍后' })[st]} · ${esc(s.updated_by)}`)
  return `<li tabindex="${i === 0 ? 0 : -1}" data-id="${esc(l.id)}" class="lead${done ? ' is-done' : ''}">
    <span class="kind k-${esc(l.kind)}">${esc(KINDS[l.kind] || l.kind)}</span>
    <div class="main">
      <a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer" class="title">${esc(l.title || l.url)}</a>
      <p class="meta">${meta.map(esc).join(' · ')}</p>
      <p class="why">${esc((l.why || []).join(' · '))}</p>
    </div>
    <div class="acts" role="group" aria-label="处理">
      <button type="button" data-act="done" data-write>已处理 <kbd>1</kbd></button>
      <button type="button" data-act="irrelevant" data-write>不相关 <kbd>2</kbd></button>
      <button type="button" data-act="forward" data-write>转交 <kbd>3</kbd></button>
      <button type="button" data-act="snooze" data-write>稍后 <kbd>H</kbd></button>
    </div>
  </li>`
}

function historyRow(h, i) {
  return `<li tabindex="${i === 0 ? 0 : -1}" data-history="${esc(h.url)}" class="lead is-done">
    <span class="kind k-品牌提及">${h.url.includes('/comment/') ? '评论' : '帖子'}</span>
    <div class="main">
      <a href="${esc(h.url)}" target="_blank" rel="noopener noreferrer" class="title">${esc(h.title || h.url)}</a>
      <p class="meta">r/${esc(sub(h.url))} · ${esc(h.created_utc.slice(0, 10))} · ${esc(h.topic || '')}</p>
      <p class="why">${esc(h.summary || '')}</p>
    </div>
  </li>`
}

function renderInbox() {
  const box = $('#inbox')
  if (app.filter === 'history') {
    const rows = app.history.filter(h => h.brand === app.brand).sort((a, b) => b.created_utc.localeCompare(a.created_utc))
    box.innerHTML = `<h2>人工核实过的品牌提及 <span class="count">${rows.length}</span></h2><ul class="list">${rows.map(historyRow).join('')}</ul>`
    return syncWrite()
  }
  const leads = leadsFor(app.brand).filter(l => (statusOf(l.id) === 'new') === (app.filter === 'open'))
  const respond = leads.filter(l => l.lane === 'respond'), opp = leads.filter(l => l.lane !== 'respond')
  const section = (title, rows, empty, offset) => `<h2>${title} <span class="count">${rows.length}</span></h2>` +
    (rows.length ? `<ul class="list">${rows.map((l, i) => leadRow(l, i + offset)).join('')}</ul>` : `<p class="empty">${empty}</p>`)
  box.innerHTML = section('待回应：品牌提及', respond, app.filter === 'open' ? '没有新的品牌提及。' : '还没有处理过品牌提及。', 0) +
    section('机会：竞品、痛点、求推荐', opp, app.filter === 'open' ? '没有新的机会。' : '还没有处理过机会。', respond.length)
  if (app.focus) $(`[data-id="${CSS.escape(app.focus)}"]`, box)?.focus({ preventScroll: true })
  syncWrite()
}

function rows() { return [...document.querySelectorAll('#inbox li.lead')] }
function move(step) {
  const list = rows(); if (!list.length) return
  const i = Math.max(0, Math.min(list.length - 1, list.indexOf(document.activeElement.closest?.('li.lead')) + step))
  list.forEach(li => { li.tabIndex = -1 })
  list[i].tabIndex = 0; list[i].focus(); list[i].scrollIntoView({ block: 'nearest' })
  app.focus = list[i].dataset.id || null
}

async function setStatus(id, status, extra = {}) {
  if (!app.me) return openLogin()
  const before = app.state.leads[id] ? { ...app.state.leads[id] } : null
  const next = { id, status, owner: extra.owner ?? before?.owner ?? null, note: extra.note ?? before?.note ?? null }
  if (status === 'snoozed') next.snooze_until = new Date(Date.now() + SNOOZE_DAYS * 864e5).toISOString()
  // Move focus to the next row before the list re-renders.
  const list = rows(), at = list.findIndex(li => li.dataset.id === id)
  app.focus = (list[at + 1] || list[at - 1])?.dataset.id || null
  app.state.leads[id] = { ...next, updated_by: app.me.name, updated_at: new Date().toISOString() }
  render()
  try {
    app.state.leads[id] = await api('/api/lead', next)
  } catch (e) {
    if (before) app.state.leads[id] = before; else delete app.state.leads[id]
    render(); toast(esc(e.message)); return
  }
  const undo = { label: '撤销', run: () => restore(id, before) }
  app.undo = undo
  const lead = app.feed.leads.find(l => l.id === id)
  if (status === 'irrelevant' && lead && lead.lane !== 'respond') {
    toast('已标为不相关。', [undo, { label: `以后屏蔽 r/${sub(lead.url)}`, run: () => addRule('subreddit', sub(lead.url)) },
      { label: '屏蔽一个词…', run: () => blockPhrase(lead) }])
  } else {
    toast(({ done: '已处理。', forwarded: `已转交 ${esc(next.owner || '')}。`, snoozed: `${SNOOZE_DAYS} 天后再出现。` })[status] || '已更新。', [undo])
  }
}

async function restore(id, before) {
  app.focus = id
  try {
    if (before) app.state.leads[id] = await api('/api/lead', before)
    else { app.state.leads[id] = await api('/api/lead', { id, status: 'new' }) }
  } catch (e) { toast(esc(e.message)) }
  render()
}

async function addRule(kind, value) {
  try {
    const rule = await api('/api/rules', { kind, value, brand: app.brand })
    app.state.rules = [...app.state.rules.filter(r => r.id !== rule.id), rule]
    toast(`下次采集起屏蔽 ${esc(kind === 'subreddit' ? 'r/' + value : '“' + value + '”')}。`, [{ label: '撤销', run: () => removeRule(rule.id) }])
  } catch (e) { toast(esc(e.message)) }
}
async function removeRule(id) {
  try { await api(`/api/rules/${id}`, null, 'DELETE'); app.state.rules = app.state.rules.filter(r => r.id !== id); toast('已取消屏蔽。') }
  catch (e) { toast(esc(e.message)) }
}

function blockPhrase(lead) {
  openSide('屏蔽一个词', `<form class="stack" id="phrase-form">
    <p>${esc(lead.title || '')}</p>
    <label>标题里包含这个词就不再收<input name="phrase" required minlength="3" maxlength="80"></label>
    <button type="submit" data-write>屏蔽</button></form>`)
  $('#phrase-form').onsubmit = e => { e.preventDefault(); addRule('phrase', e.target.phrase.value.trim()); $('#side').close() }
  $('#phrase-form input').focus()
}

// ---------- side panel ----------
function openSide(title, html) {
  $('#side-title').textContent = title
  $('#side-body').innerHTML = html
  const side = $('#side')
  if (!side.open) side.show()
  syncWrite()
}

function leadDetail(id, focusOwner) {
  const l = app.feed.leads.find(x => x.id === id); if (!l) return
  const s = app.state.leads[id] || {}
  const names = [...new Set(Object.values(app.state.leads).flatMap(x => [x.owner, x.updated_by]).filter(Boolean))]
  openSide(KINDS[l.kind] || l.kind, `
    <p><a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer" class="title">${esc(l.title || l.url)}</a></p>
    <dl class="facts">
      <dt>版块</dt><dd>r/${esc(sub(l.url))}</dd>
      <dt>收进来的原因</dt><dd>${esc((l.why || []).join(' · '))}</dd>
      <dt>来源</dt><dd>${esc(l.source)} · ${esc(ago(l.first_seen))}</dd>
      ${s.updated_by ? `<dt>最后操作</dt><dd>${esc(s.updated_by)} · ${esc(ago(s.updated_at))}</dd>` : ''}
    </dl>
    <form class="stack" id="lead-form">
      <label>转交给<input name="owner" list="names" value="${esc(s.owner || '')}" maxlength="40"></label>
      <datalist id="names">${names.map(n => `<option value="${esc(n)}">`).join('')}</datalist>
      <label>备注<textarea name="note" rows="3" maxlength="500">${esc(s.note || '')}</textarea></label>
      <div class="actions">
        <button type="submit" name="status" value="forwarded" data-write>转交</button>
        <button type="submit" name="status" value="done" data-write>已处理</button>
      </div>
    </form>`)
  const form = $('#lead-form')
  form.onsubmit = e => {
    e.preventDefault()
    const status = e.submitter?.value || 'done'
    if (status === 'forwarded' && !form.owner.value.trim()) { form.owner.focus(); return }
    setStatus(id, status, { owner: form.owner.value.trim() || null, note: form.note.value.trim() || null })
    $('#side').close()
  }
  if (focusOwner) form.owner.focus()
}

// ---------- battlefield ----------
function mentionText(v) { return (MENTION.find(m => m[0] === v) || MENTION[0])[1] }

function renderMap() {
  const box = $('#threads tbody')
  if (!app.map) {
    $('#coverage').textContent = API ? '战场数据读不到。' : '共享状态接口还没配置，战场暂不可用。'
    box.innerHTML = ''
    return
  }
  const { coverage, rivals, metrics, threads } = app.map
  const imp = Object.fromEntries(metrics.map(m => [m.query, m.impressions]))
  const score = t => t.queries.reduce((s, q) => s + (imp[q.query] || 0), 0)
  const best = t => Math.min(...t.queries.map(q => parseInt(q.position) || 99))
  threads.sort((a, b) => score(b) - score(a) || b.queries.length - a.queries.length || best(a) - best(b))
  if (coverage.checked) {
    $('#coverage').textContent = `人工核对了 ${coverage.checked} / ${coverage.total} 帖。在核对过的帖子里：` +
      rivals.map(r => `${r} ${coverage.counts[r]} 帖`).join('，') + '。'
  } else {
    const titles = Object.fromEntries(rivals.map(r => [r, threads.filter(t => t.prefilled && t.mentions[r] === 'yes').length]))
    $('#coverage').textContent = `${coverage.total} 个帖子在谷歌上为购买类搜索词排名，还没有人工核对。只看标题：` +
      rivals.map(r => `${r} ${titles[r]} 帖`).join('，') + '。'
  }
  box.innerHTML = threads.map(t => {
    const qs = t.queries.map(q => `${esc(q.query)} <b>#${esc(String(q.position).replace('s', ' 子链接'))}</b>${imp[q.query] ? ` <small>${imp[q.query].toLocaleString()} 次展示</small>` : ''}`).join('<br>')
    const named = rivals.filter(r => t.mentions[r] && !['unk', 'none'].includes(t.mentions[r]))
      .map(r => `<span class="m m-${esc(t.mentions[r])}">${esc(r)}${t.mentions[r] === 'yes' ? '' : ' ' + mentionText(t.mentions[r])}</span>`).join(' ')
    const state = t.prefilled !== 0 ? `<span class="muted">${named ? '仅标题 ' : '未核对'}</span>` : ''
    const posted = t.est_posted ? `约 ${esc(t.est_posted.slice(0, 7))}` : ''
    const ours = t.our_reply ? `<a href="${esc(t.our_reply)}" target="_blank" rel="noopener noreferrer">已回复</a>` : (t.replyable === 'no' ? '已归档' : '')
    return `<tr data-thread="${esc(t.id)}">
      <td><a href="${esc(t.url)}" target="_blank" rel="noopener noreferrer">${esc(t.title || t.url)}</a><br><small>r/${esc(t.subreddit)}</small></td>
      <td>${qs}</td><td>${posted}</td><td>${state}${named}</td>
      <td>${ours} <button type="button" class="link" data-edit="${esc(t.id)}">核对</button></td></tr>`
  }).join('')
  syncWrite()
}

function threadDetail(id) {
  const t = app.map.threads.find(x => x.id === id); if (!t) return
  const radios = (name, opts, value) => `<fieldset class="seg small"><legend>${esc(name)}</legend>` +
    opts.map(([v, label]) => `<label><input type="radio" name="${esc(name)}" value="${v}"${(value || opts[0][0]) === v ? ' checked' : ''}>${label}</label>`).join('') + '</fieldset>'
  openSide('核对帖子', `
    <p><a href="${esc(t.url)}" target="_blank" rel="noopener noreferrer" class="title">${esc(t.title || t.url)}</a></p>
    <form class="stack" id="thread-form">
      ${app.map.rivals.map(r => radios(r, MENTION, t.prefilled !== 0 ? 'unk' : t.mentions[r])).join('')}
      ${radios('还能回复吗', [['unk', '不确定'], ['yes', '能'], ['no', '已归档或锁帖']], t.replyable)}
      <label>我们的回复链接<input name="our_reply" type="url" value="${esc(t.our_reply || '')}"></label>
      <label>备注<textarea name="note" rows="2" maxlength="500">${esc(t.note || '')}</textarea></label>
      <div class="actions"><button type="submit" data-write>保存</button></div>
    </form>`)
  $('#thread-form').onsubmit = async e => {
    e.preventDefault()
    const f = new FormData(e.target)
    const body = { thread_id: id, mentions: Object.fromEntries(app.map.rivals.map(r => [r, f.get(r)])),
      replyable: f.get('还能回复吗'), our_reply: f.get('our_reply') || null, note: f.get('note') || null }
    try { await api('/api/thread-state', body); await loadMap(); renderMap(); renderSummary(); $('#side').close(); toast('已保存。') }
    catch (err) { toast(esc(err.message)) }
  }
}

// ---------- weekly ----------
function renderWeek() {
  const box = $('#week')
  const week = isoWeek(new Date())
  const inWeek = iso => iso && isoWeek(new Date(iso)) === week
  const leads = leadsFor(app.brand)
  const fresh = leads.filter(l => inWeek(l.first_seen))
  const triaged = Object.values(app.state.leads).filter(s => inWeek(s.updated_at) && leads.some(l => l.id === s.id) && s.status !== 'snoozed')
  const irrelevant = triaged.filter(s => s.status === 'irrelevant').length
  const captured = fresh.filter(l => l.lane === 'respond').length
  const precision = triaged.length >= 20 ? `，有用的占 ${Math.round(100 * (1 - irrelevant / triaged.length))}%` : ''
  let html = `<h2>${week}</h2><ul class="facts-list">
    <li>新收品牌提及 <b>${captured}</b> 条，新收机会 <b>${fresh.length - captured}</b> 条</li>
    <li>本周处理 <b>${triaged.length}</b> 条，其中不相关 <b>${irrelevant}</b> 条${precision}</li></ul>`
  const recall = app.weekly?.recall || []
  if (recall.length) {
    html += `<h2>漏抓对账</h2><table><thead><tr><th scope="col">周</th><th scope="col">Reddit Pro</th><th scope="col">监控抓到</th><th scope="col">漏了</th></tr></thead><tbody>` +
      recall.map(r => `<tr><td>${esc(r.week)}</td><td>${r.pro_count}</td><td>${r.captured}</td><td>${Math.max(0, r.pro_count - r.captured)} / ${r.pro_count}</td></tr>`).join('') + '</tbody></table>'
  }
  const cov = app.weekly?.coverage || []
  if (cov.length && app.map) {
    html += `<h2>战场趋势</h2><div class="scroll"><table><thead><tr><th scope="col">周</th><th scope="col">已核对</th>${app.map.rivals.map(r => `<th scope="col">${esc(r)}</th>`).join('')}</tr></thead><tbody>` +
      cov.slice(0, 8).map(c => `<tr><td>${esc(c.week)}</td><td>${c.checked} / ${c.total}</td>${app.map.rivals.map(r => `<td>${c.counts[r] ?? 0}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>'
  }
  box.innerHTML = html
  const form = $('#recall')
  if (!form.week.value) form.week.value = week
  form.captured.value = `监控抓到 ${captured} 条`
  form.dataset.captured = captured
}

// ---------- shell ----------
function render() { renderSummary(); renderInbox(); renderWeek() }

function syncWrite() {
  const can = Boolean(app.me && API)
  document.querySelectorAll('[data-write]').forEach(b => { b.disabled = !can })
  $('#who').textContent = app.me ? app.me.name : '登录'
}

function openLogin() {
  const dlg = $('#login'), form = $('#login-form')
  form.name.value = app.me?.name || ''
  form.code.value = ''
  $('#login-error').hidden = true
  dlg.showModal()
}

function selectTab(tab, focus) {
  document.querySelectorAll('[role=tab]').forEach(t => {
    const on = t === tab
    t.setAttribute('aria-selected', on); t.tabIndex = on ? 0 : -1
    document.getElementById(t.id.replace('tab-', 'panel-')).hidden = !on
  })
  if (focus) tab.focus()
  history.replaceState(null, '', '#' + tab.id.replace('tab-', ''))
}

function bind() {
  document.querySelectorAll('input[name=brand]').forEach(r => { r.checked = r.value === app.brand })
  $('#brand').onchange = async e => {
    app.brand = e.target.value; localStorage.setItem('brand', app.brand); app.focus = null
    const url = new URL(location); url.searchParams.set('brand', app.brand); history.replaceState(null, '', url)
    app.map = null; app.weekly = null; render(); await Promise.all([loadMap(), loadWeekly()]); renderMap(); renderWeek(); renderSummary()
  }
  $('#filter').onchange = e => { app.filter = e.target.value; app.focus = null; renderInbox() }
  $('#tabs').onclick = e => { const t = e.target.closest('[role=tab]'); if (t) selectTab(t) }
  $('#tabs').onkeydown = e => {
    const tabs = [...document.querySelectorAll('[role=tab]')], i = tabs.indexOf(document.activeElement)
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key]
    if (next != null) { e.preventDefault(); selectTab(tabs[(next + tabs.length) % tabs.length], true) }
  }
  const start = document.getElementById('tab-' + location.hash.slice(1)); if (start) selectTab(start)

  $('#who').onclick = openLogin
  $('#login-cancel').onclick = () => $('#login').close()
  $('#login-form').onsubmit = async e => {
    e.preventDefault()
    const f = e.target, prev = app.me
    app.me = { name: f.name.value.trim(), code: f.code.value }
    try {
      await api('/api/check')
      localStorage.setItem('team', JSON.stringify(app.me)); $('#login').close(); await loadState(); await loadMap(); render(); renderMap()
    } catch (err) {
      app.me = prev; $('#login-error').textContent = err.message; $('#login-error').hidden = false
    }
  }

  $('#inbox').onclick = e => {
    const li = e.target.closest('li.lead'); if (!li || !li.dataset.id) return
    const act = e.target.closest('[data-act]')?.dataset.act
    if (act === 'forward') leadDetail(li.dataset.id, true)
    else if (act === 'snooze') setStatus(li.dataset.id, 'snoozed')
    else if (act) setStatus(li.dataset.id, act)
    else if (!e.target.closest('a')) { app.focus = li.dataset.id; leadDetail(li.dataset.id) }
  }
  $('#threads').onclick = e => {
    const id = e.target.closest('[data-edit]')?.dataset.edit
    if (id) threadDetail(id)
  }
  $('#add-thread').onsubmit = async e => {
    e.preventDefault()
    const f = e.target
    try {
      await api('/api/thread', { brand: app.brand, url: f.url.value.trim(), query: f.query.value.trim(), position: f.position.value.trim() || null })
      f.reset(); await loadMap(); renderMap(); renderSummary(); toast('已添加到战场。')
    } catch (err) { toast(esc(err.message)) }
  }
  $('#recall').onsubmit = async e => {
    e.preventDefault()
    const f = e.target
    try {
      await api('/api/recall', { brand: app.brand, week: f.week.value, pro_count: Number(f.pro.value), captured: Number(f.dataset.captured) })
      await loadWeekly(); renderWeek(); toast('已保存。')
    } catch (err) { toast(esc(err.message)) }
  }

  document.addEventListener('keydown', e => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return
    if (e.key === 'Escape' && $('#side').open) { $('#side').close(); if (app.focus) $(`[data-id="${CSS.escape(app.focus)}"]`)?.focus(); return }
    if (e.target.closest('input, textarea, select, dialog[open]') || $('#panel-inbox').hidden) return
    const li = document.activeElement.closest?.('li.lead')
    const key = e.key.toLowerCase()
    if (key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); move(li ? 1 : 0) }
    else if (key === 'k' || e.key === 'ArrowUp') { e.preventDefault(); move(-1) }
    else if (key === 'z' && app.undo) { app.undo.run(); app.undo = null; $('#toast').hidden = true }
    else if (!li) return
    else if (li.dataset.history) { if (key === 'o' || e.key === 'Enter') { e.preventDefault(); window.open(li.dataset.history, '_blank', 'noopener') } }
    else if (key === '1') setStatus(li.dataset.id, 'done')
    else if (key === '2') setStatus(li.dataset.id, 'irrelevant')
    else if (key === '3') { e.preventDefault(); leadDetail(li.dataset.id, true) }
    else if (key === 'h') setStatus(li.dataset.id, 'snoozed')
    else if (key === 'o') window.open($('a', li).href, '_blank', 'noopener')
    // preventDefault: show() moves focus into the panel and Enter would otherwise press its close button.
    else if (e.key === 'Enter' && e.target === li) { e.preventDefault(); leadDetail(li.dataset.id) }
  })
  $('#inbox').addEventListener('focusin', e => { const li = e.target.closest('li.lead'); if (li) app.focus = li.dataset.id || null })
}

bind()
syncWrite()
load()
// Colleagues' changes show up within about 5 seconds while the page is visible.
setInterval(async () => {
  if (document.visibilityState !== 'visible' || !API) return
  if (await loadState(true)) { renderSummary(); renderInbox(); renderWeek() }
}, 5000)
