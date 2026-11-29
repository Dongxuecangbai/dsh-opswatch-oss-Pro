// 干活库插件：卡点/故障/错题 + 花费与上下文。
// 数据：~/.opswatch/ops.db、~/.opswatch/memory.db、~/.opswatch/ctx.db。各库独立 try/catch，互不拖垮。
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { DatabaseSync } from 'node:sqlite'

export const name = 'local-opswatch'

const HOME = process.env.HOME || os.homedir() || '.'
const OPS_DB = process.env.OPSWATCH_DB || path.join(HOME, '.opswatch/ops.db')
const MEM_DB = process.env.OPSWATCH_MEM || path.join(HOME, '.opswatch/memory.db')
const CTX_DB = process.env.OPSWATCH_CTX || path.join(HOME, '.opswatch/ctx.db')
const OPS = process.env.OPSWATCH_CLI || path.join(HOME, '.opswatch/ops.py')

const CACHE_DIR = path.join(HOME, '.dsh/storages/session_projcache/sessions')
// 元/百万 token，按自己用的模型改
const PRICE = { in: 4, cached: 1, out: 16 }

const n = (v) => (typeof v === 'number' && isFinite(v) ? v : 0)
const dayOf = (ms) => new Date(ms).toISOString().slice(0, 10)
const costOf = (u) => (n(u.inTok) * PRICE.in + n(u.cached) * PRICE.cached + n(u.outTok) * PRICE.out) / 1e6
const who = (v) => (v >= 10000 ? Math.round(v / 1000) + 'k' : String(v))

function openCtx() {
  const db = new DatabaseSync(CTX_DB)
  db.exec('create table if not exists usage(sid text primary key, day text, inTok integer, cached integer, outTok integer, ctx integer, mtime integer)')
  db.exec('create table if not exists daily(day text primary key, inTok integer, cached integer, outTok integer)')
  return db
}

function addDaily(db, day, a, b, c) {
  const cur = db.prepare('select inTok, cached, outTok from daily where day = ?').get(day)
  if (cur) db.prepare('update daily set inTok=?, cached=?, outTok=? where day=?').run(n(cur.inTok) + a, n(cur.cached) + b, n(cur.outTok) + c, day)
  else db.prepare('insert into daily(day,inTok,cached,outTok) values(?,?,?,?)').run(day, a, b, c)
}

function scanCtx() {
  let files = []
  try { files = fs.readdirSync(CACHE_DIR).filter((f) => f.endsWith('.json')) } catch (e) { return }
  const db = openCtx()
  const up = db.prepare('insert into usage(sid,day,inTok,cached,outTok,ctx,mtime) values(?,?,?,?,?,?,?) on conflict(sid) do update set day=excluded.day, inTok=excluded.inTok, cached=excluded.cached, outTok=excluded.outTok, ctx=excluded.ctx, mtime=excluded.mtime')
  const get = db.prepare('select inTok, cached, outTok from usage where sid = ?')
  for (const f of files) {
    const full = path.join(CACHE_DIR, f)
    let st; let j
    try { st = fs.statSync(full); j = JSON.parse(fs.readFileSync(full, 'utf8')) } catch (e) { continue }
    const rows = (j && j.record && j.record.rows) || {}
    const tot = rows.tokenUsage && rows.tokenUsage.val && rows.tokenUsage.val.totals
    const ctxTok = rows.contextPressure && rows.contextPressure.val && rows.contextPressure.val.surfaceTokens
    if (!tot && !ctxTok) continue
    const a = n(tot && tot.uncachedInputTokens), b = n(tot && tot.cacheReadTokens), c = n(tot && tot.outputTokens)
    const sid = f.replace(/\.json$/, '')
    const prev = get.get(sid)
    if (prev) addDaily(db, dayOf(Date.now()), a >= n(prev.inTok) ? a - n(prev.inTok) : a, b >= n(prev.cached) ? b - n(prev.cached) : b, c >= n(prev.outTok) ? c - n(prev.outTok) : c)
    else addDaily(db, dayOf(Date.now()), a, b, c)
    up.run(sid, dayOf(st.mtimeMs), a, b, c, n(ctxTok), st.mtimeMs)
  }
  db.close()
}

function todayCost() {
  try {
    const db = openCtx()
    const r = db.prepare('select inTok, cached, outTok from daily where day = ?').get(dayOf(Date.now()))
    db.close()
    return r ? costOf(r) : 0
  } catch (e) { return 0 }
}

function todayTokens() {
  try {
    const db = openCtx()
    const r = db.prepare('select inTok, cached, outTok from daily where day = ?').get(dayOf(Date.now()))
    db.close()
    return r ? n(r.inTok) + n(r.outTok) : 0
  } catch (e) { return 0 }
}

export function apply(ctx) {
  ctx.inject(['dshGo'], (ctx) => {
    // 记卡点：第一行"什么时候"，其余"必做"
    ctx.dshGo.on('log', (scope, event) => {
      const zh = !String(event.locale).startsWith('en')
      const text = String(scope.draft ?? '').trim()
      if (text === '') return { toast: zh ? '输入框是空的' : 'The composer is empty' }
      const lines = text.split('\n').filter((l) => l.trim() !== '')
      const when = lines[0].replace(/^[-*\d.、\s]+/, '').slice(0, 80)
      const must = (lines.slice(1).join(' ') || when).slice(0, 300)
      try {
        const db = new DatabaseSync(OPS_DB)
        db.prepare('INSERT INTO gate(when_task, must_do, why, evidence, confidence, verified) VALUES(?,?,?,?,?,0)').run(when, must, null, zh ? '插件手动记入' : 'logged from plugin', 2)
        db.close()
        return { toast: zh ? '记下了（未验证）：' + when.slice(0, 10) : 'Saved (unverified)' }
      } catch (e) {
        return { toast: zh ? '没写进去，库打不开' : 'Could not write' }
      }
    })

    // 卡点与故障面板（原有）
    ctx.dshGo.panel('gates', {
      view: () => ({
        v: 2,
        type: 'stack',
        title: '卡点与故障',
        children: [
          { type: 'keyValue', items: [['卡点', { $: 'data.g' }], ['故障模式', { $: 'data.f' }], ['未修错题', { $: 'data.r' }]] },
          { type: 'text', text: { $: 'data.hint' }, tone: 'muted' },
          { type: 'text', text: { $: 'data.sec1' } },
          { type: 'list', items: { $: 'data.gates' } },
          { type: 'text', text: { $: 'data.sec2' } },
          { type: 'list', items: { $: 'data.faults' } },
          { type: 'text', text: { $: 'data.sec3' } },
          { type: 'list', items: { $: 'data.regress' } },
          { type: 'actions', items: [{ label: '生成开工命令', action: 'cmd' }] },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          const out = {
            g: '—', f: '—', r: '—',
            hint: zh ? '✓ 已验证，? 只是线索。开工前先看一遍。' : '✓ verified, ? lead only.',
            sec1: zh ? '卡点' : 'Gates', sec2: zh ? '故障模式（只注入 model 层）' : 'Faults (model only)',
            sec3: zh ? '答错的旧题' : 'Regressions',
            gates: [], faults: [], regress: [],
          }
          try {
            const db = new DatabaseSync(OPS_DB, { readOnly: true })
            const gates = db.prepare('SELECT id, when_task, must_do, verified FROM gate ORDER BY verified DESC, id').all()
            const faults = db.prepare('SELECT id, layer, pattern, fix, verified FROM fault ORDER BY verified DESC, id').all()
            db.close()
            out.g = gates.length
            out.f = faults.length
            out.gates = gates.map((x) => ({ title: (x.verified ? '✓ ' : '? ') + String(x.when_task).slice(0, 36), subtitle: String(x.must_do).slice(0, 60), tone: x.verified ? undefined : 'warn' }))
            out.faults = faults.map((x) => ({ title: (x.verified ? '✓ ' : '? ') + x.layer + '｜' + String(x.pattern).slice(0, 30), subtitle: String(x.fix).slice(0, 52), tone: x.layer === 'model' ? (x.verified ? 'good' : 'warn') : undefined }))
          } catch (e) {
            out.hint = zh ? 'ops 库读不到：' + OPS_DB : 'ops db unreadable'
          }
          try {
            const mem = new DatabaseSync(MEM_DB, { readOnly: true })
            const reg = mem.prepare("SELECT id, question, wrong FROM regress WHERE status = 'open' ORDER BY id").all()
            mem.close()
            out.r = reg.length
            out.regress = reg.map((x) => ({ title: '错题 ' + x.id + '：' + String(x.question).slice(0, 28), subtitle: '答过：' + String(x.wrong ?? '').slice(0, 24), tone: 'warn', action: { id: 'fix', args: { id: Number(x.id) } } }))
          } catch (e) { out.r = '—' }
          emit(out)
        }
        pull()
        const timer = setInterval(pull, 30_000)
        return () => clearInterval(timer)
      },
      actions: {
        cmd: () => ({ insert: 'python3 ' + OPS + ' before ', toast: '补上任务名再发' }),
        fix: (scope, event) => {
          const id = Number(event.value?.id)
          if (!Number.isFinite(id)) return { toast: '没拿到编号' }
          try {
            const mem = new DatabaseSync(MEM_DB)
            mem.prepare("UPDATE regress SET status = 'fixed' WHERE id = ?").run(id)
            mem.close()
            return { toast: '错题 ' + id + ' 标成修好了', refresh: true }
          } catch (e) { return { toast: '改不动，库打不开' } }
        },
      },
    })

    // 幻觉自查面板：列出内置的编造形态和改法
    ctx.dshGo.panel('halluc', {
      view: () => ({
        v: 2,
        type: 'stack',
        title: '幻觉自查',
        children: [
          { type: 'keyValue', items: [['模式', { $: 'data.n' }], ['库', { $: 'data.db' }]] },
          { type: 'text', text: { $: 'data.hint' }, tone: 'muted' },
          { type: 'list', items: { $: 'data.items' } },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          try {
            const db = new DatabaseSync(OPS_DB, { readOnly: true })
            const rows = db.prepare('SELECT name, symptom, fix, severity FROM hallucination ORDER BY severity DESC, id').all()
            db.close()
            emit({
              n: rows.length,
              db: 'ops.db',
              hint: zh ? '命中形态不等于结论错，只是提醒你回去核对。' : 'A hit is a prompt to re-check, not a verdict.',
              items: rows.map((r) => ({
                title: r.severity + '★ ' + r.name,
                subtitle: String(r.symptom).slice(0, 40),
                tone: r.severity >= 5 ? 'bad' : r.severity >= 4 ? 'warn' : undefined,
              })),
            })
          } catch (e) {
            emit({ n: 0, db: '缺 hallucination 表', hint: zh ? '跑一次 cli/halluc.py seed' : 'run cli/halluc.py seed', items: [] })
          }
        }
        pull()
        const t = setInterval(pull, 60_000)
        return () => clearInterval(t)
      },
    })

    // 状态条：今日花费 + 当前会话上下文
    ctx.dshGo.strip('spend', (scope, emit) => {
      const tick = () => {
        try {
          scanCtx()
          let ctxTok = 0
          if (scope && scope.sessionId) {
            const db = openCtx()
            const r = db.prepare('select ctx from usage where sid = ?').get(scope.sessionId)
            db.close()
            ctxTok = n(r && r.ctx)
          }
          const warn = ctxTok > 200000 ? '⚠ ' : ''
          const c = todayCost()
          emit({ text: warn + '今日 ¥' + (c >= 1 ? c.toFixed(1) : c.toFixed(2)) + ' · ctx ' + who(ctxTok), icon: 'coin' })
        } catch (e) {}
      }
      tick()
      const t = setInterval(tick, 60_000)
      return () => clearInterval(t)
    })

    // 花费与上下文面板
    ctx.dshGo.panel('spend-detail', {
      view: () => ({
        v: 2,
        type: 'stack',
        title: '花费与上下文',
        children: [
          { type: 'metric', label: '今日', value: { $: 'data.today' }, tone: 'warn' },
          { type: 'chart', kind: 'bar', categories: { $: 'data.days' }, series: [{ name: '元', values: { $: 'data.costs' } }], unit: '元' },
          { type: 'text', text: { $: 'data.sec' } },
          { type: 'list', items: { $: 'data.top' } },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const push = () => {
          try {
            scanCtx()
            const db = openCtx()
            const w = db.prepare('select day, inTok, cached, outTok from daily order by day desc limit 7').all().reverse()
            const top = db.prepare('select sid, ctx, inTok+cached+outTok as tok from usage order by tok desc limit 5').all()
            db.close()
            const c = todayCost()
            emit({
              today: '¥' + (c >= 1 ? c.toFixed(1) : c.toFixed(2)) + ' · ' + who(todayTokens()) + ' tok',
              days: w.map((d) => d.day.slice(5)),
              costs: w.map((d) => +costOf(d).toFixed(2)),
              sec: zh ? '最占地方的会话' : 'Heaviest sessions',
              top: top.map((t) => ({ title: String(t.sid).slice(0, 18), subtitle: who(t.tok) + ' token · ctx ' + who(t.ctx) })),
            })
          } catch (e) {}
        }
        push()
        const t = setInterval(push, 30_000)
        return () => clearInterval(t)
      },
    })
  })
}