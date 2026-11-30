// 干活库插件（v0.3.4）：一块面板 + 输入框上的计数胶囊 + 加号菜单 + 长按存记忆。
// 写入、召回仍由会话里的助手按 AGENTS.md 自动做；这里只补「能看见、能点」的入口。
import path from 'node:path'
import os from 'node:os'
import { DatabaseSync } from 'node:sqlite'

export const name = 'local-opswatch'

const HOME = process.env.HOME || os.homedir() || '.'
const OPS_DB = process.env.OPSWATCH_DB || path.join(HOME, '.opswatch/ops.db')
const MEM_DB = process.env.OPSWATCH_MEM || path.join(HOME, '.opswatch/facts.db')

const QUERY_GATE = '查卡点：先翻 ~/.opswatch/ops.db 的 gate 表，找和这次任务同类的旧卡点，把症状和上次怎么躲的列出来，再开工。'
const LOG_GATE = '记卡点：把刚才这个错记进 ~/.opswatch/ops.db 的 gate 表——任务、症状、原因、下次怎么躲、能不能自动避开。'

// 有效权重 < 1 算「快淡没了」
const FADING_SQL = "SELECT COUNT(*) c FROM memory WHERE (julianday('now','localtime') - " +
  "julianday(COALESCE(updated_at, created_at, 'now'))) > half_life_days * " +
  "(CASE weight WHEN 1 THEN 0 WHEN 2 THEN 1 WHEN 3 THEN 1.585 WHEN 4 THEN 2 ELSE 2.322 END)"

const localToday = () => {
  const d = new Date()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return d.getFullYear() + '-' + m + '-' + day
}

const expired = (tags) => {
  if (!tags) return false
  const today = localToday()
  return String(tags).split(/[\s,，、]+/).some((t) => t.startsWith('drop:') && t.slice(5) < today)
}

// 只读一次库：胶囊和面板都用它，读不到就返回 null，不抛。
const peek = () => {
  const out = {
    total: 0, open: 0, fading: 0, gates: 0, regress: 0, halluc: 0,
    recent: [], threads: [], memOk: false,
  }
  try {
    const db = new DatabaseSync(MEM_DB, { readOnly: true })
    out.total = db.prepare('SELECT COUNT(*) c FROM memory').get().c
    out.open = db.prepare("SELECT COUNT(*) c FROM thread WHERE status = 'open'").get().c
    try { out.fading = db.prepare(FADING_SQL).get().c } catch (e) { out.fading = '—' }
    try { out.regress = db.prepare("SELECT COUNT(*) c FROM regress WHERE status = 'open'").get().c } catch (e) { out.regress = '—' }
    const rows = db.prepare('SELECT kind, body, weight, sensitivity_tier, tags FROM memory ORDER BY id DESC LIMIT 200').all()
    out.recent = rows.filter((r) => !expired(r.tags)).slice(0, 6).map((r) => {
      const t = r.sensitivity_tier || 'S0'
      return t !== 'S0'
        ? { title: '[' + r.kind + '] [' + t + ']', subtitle: '谨慎内容', tone: 'warn' }
        : { title: '[' + r.kind + ']', subtitle: String(r.body).slice(0, 56) }
    })
    out.threads = db.prepare("SELECT title, due_at, sensitivity_tier FROM thread WHERE status = 'open' ORDER BY id").all()
      .map((t) => {
        const tier = t.sensitivity_tier || 'S0'
        return {
          title: tier === 'S0' ? String(t.title).slice(0, 40) : '（谨慎待办）',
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
    try { out.halluc = ops.prepare('SELECT COUNT(*) c FROM hallucination').get().c } catch (e) { out.halluc = '—' }
    ops.close()
  } catch (e) { out.gates = '—' }
  return out
}

export function apply(ctx) {
  ctx.inject(['dshGo'], (ctx) => {
    // 输入框上面那一行：一眼看到数和卡点，点开就是面板。
    ctx.dshGo.strip('brain-chip', (scope, emit, caps) => {
      const zh = !String(caps.locale).startsWith('en')
      const tick = () => {
        const s = peek()
        if (s.memOk) emit({ text: (zh ? '记忆 ' : 'Mem ') + s.total + (zh ? ' · 卡点 ' : ' · Gates ') + s.gates, icon: 'save' })
        else emit({ text: zh ? '脑子：库读不到' : 'Brain: no db', icon: 'save', tone: 'warn' })
      }
      tick()
      const timer = setInterval(tick, 60_000)
      return () => clearInterval(timer)
    })

    // 长按助手回复 → 存进记忆（只写输入框，绝不自动发送）。
    ctx.dshGo.on('save-mem', (scope) => {
      const body = String(scope.message || '').trim()
      if (!body) return { toast: '这条没有文字' }
      return { insert: '把上面这条记进长期记忆：kind 你来定（fact / event / pref），body 用原话别改写，标好敏感级别。\n\n' + body.slice(0, 1500) }
    })

    ctx.dshGo.panel('brain', {
      view: (scope, caps) => {
        const zh = !String(caps.locale || 'zh').startsWith('en')
        return {
          v: 2,
          type: 'stack',
          title: '脑子',
          children: [
            { type: 'keyValue', items: [
              ['记忆', { $: 'data.total' }],
              ['待办', { $: 'data.open' }],
              ['快淡没', { $: 'data.fading' }],
              ['卡点', { $: 'data.gates' }],
              ['幻觉规则', { $: 'data.halluc' }],
              ['错题', { $: 'data.regress' }],
            ] },
            { type: 'actions', items: [
              { label: zh ? '刷新' : 'Refresh', action: 'refresh', icon: 'refresh' },
              { label: zh ? '查卡点' : 'Gates', action: 'querygate', icon: 'search' },
              { label: zh ? '记卡点' : 'Log gate', action: 'loggate', icon: 'flag' },
            ] },
            { type: 'text', text: { $: 'data.hint' }, tone: 'muted' },
            { type: 'list', items: { $: 'data.recent' } },
            { type: 'text', text: { $: 'data.sec2' } },
            { type: 'list', items: { $: 'data.threads' } },
          ],
        }
      },
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          const s = peek()
          emit({
            ...s,
            hint: s.memOk
              ? (zh ? '自动记、自动捞；这里只是让你看一眼。S1/S2 不显示正文。' : 'Automatic. Tiered entries hidden.')
              : (zh ? '库读不到：' + MEM_DB : 'db unreadable: ' + MEM_DB),
            sec2: zh ? '还挂着的' : 'Open threads',
          })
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
