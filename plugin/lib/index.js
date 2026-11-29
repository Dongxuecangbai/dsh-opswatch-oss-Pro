// 干活库插件（v0.2）：只有一块面板。用户不用点任何东西。
// 写入、召回、归档都由会话里的助手按 AGENTS.md 自动做；这里只负责「看一眼」。
import path from 'node:path'
import os from 'node:os'
import { DatabaseSync } from 'node:sqlite'

export const name = 'local-opswatch'

const HOME = process.env.HOME || os.homedir() || '.'
const OPS_DB = process.env.OPSWATCH_DB || path.join(HOME, '.opswatch/ops.db')
const MEM_DB = process.env.OPSWATCH_MEM || path.join(HOME, '.opswatch/facts.db')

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

export function apply(ctx) {
  ctx.inject(['dshGo'], (ctx) => {
    ctx.dshGo.panel('brain', {
      view: () => ({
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
          { type: 'text', text: { $: 'data.hint' }, tone: 'muted' },
          { type: 'list', items: { $: 'data.recent' } },
          { type: 'text', text: { $: 'data.sec2' } },
          { type: 'list', items: { $: 'data.threads' } },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          const out = {
            total: 0, open: 0, fading: 0, gates: 0, regress: 0, halluc: 0,
            hint: zh ? '自动记、自动捞；这里只是让你看一眼。S1/S2 不显示正文。' : 'Automatic. Tiered entries hidden.',
            sec2: zh ? '还挂着的' : 'Open threads',
            recent: [], threads: [],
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
              if (t !== 'S0') return { title: '[' + r.kind + '] [' + t + ']', subtitle: zh ? '谨慎内容' : 'hidden', tone: 'warn' }
              return { title: '[' + r.kind + ']', subtitle: String(r.body).slice(0, 56) }
            })
            out.threads = db.prepare("SELECT title, due_at, sensitivity_tier FROM thread WHERE status = 'open' ORDER BY id").all()
              .map((t) => {
                const tier = t.sensitivity_tier || 'S0'
                const title = tier === 'S0' ? String(t.title).slice(0, 40) : (zh ? '（谨慎待办）' : '(hidden)')
                return { title, subtitle: t.due_at ? t.due_at : undefined, tone: tier === 'S0' ? undefined : 'warn' }
              })
            db.close()
          } catch (e) {
            out.hint = zh ? '库读不到：' + MEM_DB : 'db unreadable'
          }
          try {
            const ops = new DatabaseSync(OPS_DB, { readOnly: true })
            out.gates = ops.prepare('SELECT COUNT(*) c FROM gate').get().c
            try { out.halluc = ops.prepare('SELECT COUNT(*) c FROM hallucination').get().c } catch (e) { out.halluc = '—' }
            ops.close()
          } catch (e) { out.gates = '—' }
          emit(out)
        }
        pull()
        const timer = setInterval(pull, 60_000)
        return () => clearInterval(timer)
      },
    })
  })
}