// 干活库插件（v0.3.6）：一块面板 + 输入框上的计数胶囊 + 加号菜单 + 长按存记忆。
// 面板按「记事本」长：一行数字、一串条目、三个按钮。不用指标卡，不用分区标题。
import path from 'node:path'
import os from 'node:os'
import { DatabaseSync } from 'node:sqlite'

export const name = 'local-opswatch'

const HOME = process.env.HOME || os.homedir() || '.'
const OPS_DB = process.env.OPSWATCH_DB || path.join(HOME, '.opswatch/ops.db')
const MEM_DB = process.env.OPSWATCH_MEM || path.join(HOME, '.opswatch/facts.db')

const QUERY_GATE = '查卡点：先翻 ~/.opswatch/ops.db 的 gate 表，找和这次任务同类的旧卡点，把症状和上次怎么躲的列出来，再开工。'
const LOG_GATE = '记卡点：把刚才这个错记进 ~/.opswatch/ops.db 的 gate 表——任务、症状、原因、下次怎么躲、能不能自动避开。'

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
// 条目正文掐到 26 字，去掉开头重复的日期，让它像一条笔记而不是一段摘要。
const brief = (s) => {
  const t = String(s || '').replace(/^\d{4}-\d{2}-\d{2}\s*/, '').trim()
  return t.length > 26 ? t.slice(0, 26) + '…' : t
}

const peek = () => {
  const out = { total: 0, open: 0, fading: 0, gates: 0, rule: 0, regress: 0, memOk: false, recent: [], threads: [] }
  try {
    const db = new DatabaseSync(MEM_DB, { readOnly: true })
    out.total = db.prepare('SELECT COUNT(*) c FROM memory').get().c
    out.open = db.prepare("SELECT COUNT(*) c FROM thread WHERE status = 'open'").get().c
    try { out.fading = db.prepare(FADING_SQL).get().c } catch (e) { out.fading = '—' }
    try { out.regress = db.prepare("SELECT COUNT(*) c FROM regress WHERE status = 'open'").get().c } catch (e) { out.regress = 0 }
    const rows = db.prepare('SELECT kind, body, sensitivity_tier, tags, COALESCE(created_at, updated_at) t FROM memory ORDER BY id DESC LIMIT 200').all()
    out.recent = rows.filter((r) => !expired(r.tags)).slice(0, 8).map((r) => {
      const tier = r.sensitivity_tier || 'S0'
      if (tier !== 'S0') return { title: '谨慎内容', subtitle: (KIND[r.kind] || r.kind) + ' · ' + tier, tone: 'warn' }
      return { title: brief(r.body), subtitle: md(r.t) + ' · ' + (KIND[r.kind] || r.kind) }
    })
    if (!out.recent.length) out.recent = [{ title: '还没有记录' }]
    out.threads = db.prepare("SELECT title, due_at, sensitivity_tier FROM thread WHERE status = 'open' ORDER BY id").all()
      .map((t) => {
        const tier = t.sensitivity_tier || 'S0'
        return {
          title: tier === 'S0' ? String(t.title).slice(0, 26) : '谨慎待办',
          subtitle: t.due_at || undefined,
          tone: tier === 'S0' ? undefined : 'warn',
        }
      })
    db.close()
    out.memOk = true
  } catch (e) { /* 库不在或表缺，面板降级 */ }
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
            : (zh ? '库读不到：' + MEM_DB : 'no db: ' + MEM_DB)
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
