// 干活库插件（v0.3.8）：一块面板 + 输入框上的计数胶囊 + 加号菜单 + 长按存记忆。
// 面板按「记事本」长：一行数字、一串条目、三个按钮。
import path from 'node:path'
import os from 'node:os'
import { readFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'

export const name = 'local-opswatch'

const HOME = process.env.HOME || os.homedir() || '.'
const DEFAULT_MEM = path.join(HOME, '.opswatch/facts.db')
// 库路径优先级：环境变量 > ~/.opswatch/config.json > 默认位置。
// config.json 给「库不放在 ~/.opswatch 下」的人用。
let cfg = {}
try { cfg = JSON.parse(readFileSync(path.join(HOME, '.opswatch/config.json'), 'utf8')) } catch (e) { /* 没配就用默认 */ }
const OPS_DB = process.env.OPSWATCH_DB || cfg.ops || path.join(HOME, '.opswatch/ops.db')
const MEM_DB = process.env.OPSWATCH_MEM || cfg.mem || DEFAULT_MEM

const QUERY_GATE = '查卡点：先翻 ops 库的 gate 表，找和这次任务同类的旧卡点，把症状和上次怎么躲的列出来，再开工。'
const LOG_GATE = '记卡点：把刚才这个错记进 ops 库的 gate 表——任务、症状、原因、下次怎么躲、能不能自动避开。'

const KIND = { fact: '事实', event: '事', pref: '偏好', quote: '原话', lesson: '教训' }

// 有效权重 < 1 算「快淡没了」
const FADING_SQL = "SELECT COUNT(*) c FROM memory WHERE (julianday('now','localtime') - " +
  "julianday(COALESCE(updated_at, created_at, 'now'))) > half_life_days * " +
  "(CASE weight WHEN 1 THEN 0 WHEN 2 THEN 1 WHEN 3 THEN 1.585 WHEN 4 THEN 2 ELSE 2.322 END)"

const localToday = () => {
  const d = new Date()
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0')
}

const expired = (tags) => {
  if (!tags) return false
  const today = localToday()
  return String(tags).split(/[\s,，、]+/).some((t) => t.startsWith('drop:') && t.slice(5) < today)
}

const md = (v) => String(v || '').slice(5, 10)
// 正文掐到 26 字，去掉开头重复的日期，像一条笔记而不是一段摘要。
const brief = (s) => {
  const t = String(s || '').replace(/^\d{4}-\d{2}-\d{2}\s*/, '').trim()
  return t.length > 26 ? t.slice(0, 26) + '…' : t
}

// 配好的库打不开时退到默认位置；两个都打不开才算真读不到。
const openMem = () => {
  const cands = MEM_DB === DEFAULT_MEM ? [MEM_DB] : [MEM_DB, DEFAULT_MEM]
  for (const p of cands) {
    try { return { db: new DatabaseSync(p, { readOnly: true }), p } } catch (e) { /* 试下一个 */ }
  }
  return null
}

// 每张表单独兜底：缺表缺列只掉那一项，不拖垮整块面板。
const peek = () => {
  const out = { total: 0, open: 0, fading: 0, gates: 0, rule: 0, regress: 0, memOk: false, memPath: MEM_DB, recent: [], threads: [] }
  const mem = openMem()
  if (mem) {
    const db = mem.db
    out.memPath = mem.p
    try {
      out.total = db.prepare('SELECT COUNT(*) c FROM memory').get().c
      out.memOk = true
      try { out.open = db.prepare("SELECT COUNT(*) c FROM thread WHERE status = 'open'").get().c } catch (e) { /* 旧库没这列 */ }
      try { out.fading = db.prepare(FADING_SQL).get().c } catch (e) { out.fading = '—' }
      try { out.regress = db.prepare("SELECT COUNT(*) c FROM regress WHERE status = 'open'").get().c } catch (e) { /* 旧库没这表 */ }
      try {
        const rows = db.prepare('SELECT kind, body, sensitivity_tier, tags, COALESCE(created_at, updated_at) t FROM memory ORDER BY id DESC LIMIT 200').all()
        out.recent = rows.filter((r) => !expired(r.tags)).slice(0, 8).map((r) => {
          const tier = r.sensitivity_tier || 'S0'
          if (tier !== 'S0') return { title: '谨慎内容', subtitle: (KIND[r.kind] || r.kind) + ' · ' + tier, tone: 'warn' }
          return { title: brief(r.body), subtitle: md(r.t) + ' · ' + (KIND[r.kind] || r.kind) }
        })
      } catch (e) { /* 读不出条目就空着 */ }
      if (!out.recent.length) out.recent = [{ title: '还没有记录' }]
      try {
        out.threads = db.prepare("SELECT title, due_at FROM thread WHERE status = 'open' ORDER BY id").all()
          .map((t) => ({ title: String(t.title).slice(0, 26), subtitle: t.due_at || undefined }))
      } catch (e) { /* thread 缺列就跳过 */ }
    } catch (e) { /* 表都读不出 */ }
    try { db.close() } catch (e) { /* ignore */ }
  }
  try {
    const ops = new DatabaseSync(OPS_DB, { readOnly: true })
    out.gates = ops.prepare('SELECT COUNT(*) c FROM gate').get().c
    try { out.rule = ops.prepare('SELECT COUNT(*) c FROM hallucination').get().c } catch (e) { out.rule = '—' }
    ops.close()
  } catch (e) { out.gates = '—'; out.rule = '—' }
  return out
}

export function apply(ctx) {
  ctx.inject(['dshGo'], (ctx) => {
    ctx.dshGo.strip('brain-chip', (scope, emit, caps) => {
      const zh = !String(caps.locale).startsWith('en')
      const tick = () => {
        const s = peek()
        emit({ text: s.memOk ? (zh ? '记忆 ' + s.total + ' · 卡点 ' + s.gates : s.total + ' · gates ' + s.gates) : (zh ? '库读不到' : 'no db'), icon: 'save' })
      }
      tick()
      const timer = setInterval(tick, 60_000)
      return () => clearInterval(timer)
    })

    ctx.dshGo.on('save-mem', (scope) => {
      const body = String(scope.message || '').trim()
      if (!body) return { toast: '这条没有文字' }
      return { insert: '把上面这条记进长期记忆：kind 你来定（fact / event / pref），body 用原话别改写，标好敏感级别。\n\n' + body.slice(0, 1500) }
    })

    ctx.dshGo.panel('brain', {
      view: () => ({
        v: 2,
        type: 'stack',
        children: [
          { type: 'text', text: { $: 'data.line' }, style: { size: 'caption' } },
          { type: 'list', items: { $: 'data.recent' } },
          { type: 'list', items: { $: 'data.threads' } },
          { type: 'actions', items: [
            { label: '刷新', action: 'refresh' },
            { label: '查卡点', action: 'querygate' },
            { label: '记卡点', action: 'loggate' },
          ] },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          const s = peek()
          const line = s.memOk
            ? [s.total + (zh ? ' 条' : ''), (zh ? '待办 ' : 'open ') + s.open, (zh ? '卡点 ' : 'gates ') + s.gates, (zh ? '规则 ' : 'rules ') + s.rule].join(' · ')
            : (zh ? '库读不到：' + s.memPath : 'no db: ' + s.memPath)
          emit({ ...s, line })
        }
        pull()
        const timer = setInterval(pull, 60_000)
        return () => clearInterval(timer)
      },
      actions: {
        refresh: () => ({ refresh: true }),
        querygate: () => ({ insert: QUERY_GATE }),
        loggate: () => ({ insert: LOG_GATE }),
      },
    })
  })
}
