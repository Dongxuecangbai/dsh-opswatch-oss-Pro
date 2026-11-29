// 干活库插件：卡点/故障/错题 + 长期记忆。
// 数据：~/.opswatch/ops.db、~/.opswatch/memory.db。各库独立 try/catch，互不拖垮。
import fs from 'node:fs'
import { execFileSync } from 'node:child_process'
import path from 'node:path'
import os from 'node:os'
import { DatabaseSync } from 'node:sqlite'

export const name = 'local-opswatch'

const HOME = process.env.HOME || os.homedir() || '.'
const OPS_DB = process.env.OPSWATCH_DB || path.join(HOME, '.opswatch/ops.db')
const MEM_DB = process.env.OPSWATCH_MEM || path.join(HOME, '.opswatch/memory.db')
const OPS = process.env.OPSWATCH_CLI || path.join(HOME, '.opswatch/ops.py')
const MEMO = process.env.OPSWATCH_MEMO || path.join(HOME, '.opswatch/memo.py')
const SCAN = process.env.OPSWATCH_SCAN || path.join(HOME, '.opswatch/scanner.py')
const SCAN_DL = process.env.OPSWATCH_SCAN_DIR || '/sdcard/Download'
const SCAN_LOG = path.join(HOME, '.opswatch/scan.jsonl')

// 有效权重 < 1 算「快淡没了」：weight × 0.5^(龄期/半衰期) < 1
const FADING_SQL = `SELECT COUNT(*) c FROM memory
  WHERE (julianday('now','localtime') - julianday(COALESCE(updated_at, created_at, 'now'))) >
        half_life_days * (CASE weight WHEN 1 THEN 0 WHEN 2 THEN 1 WHEN 3 THEN 1.585
                          WHEN 4 THEN 2 ELSE 2.322 END)`

// tags 里写了 drop:2023-01-01 且过期了，就别再端出来
const expired = (tags) => {
  if (!tags) return false
  const today = new Date().toISOString().slice(0, 10)
  return String(tags).split(/[\s,，、]+/).some((t) => t.startsWith('drop:') && t.slice(5) < today)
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

    // 脚本体检：扫下载目录里的 sh，发现格机脚本就隔离；不调模型，不花 token
    ctx.dshGo.panel('scan', {
      view: () => ({
        v: 2,
        type: 'stack',
        title: '脚本体检',
        children: [
          { type: 'keyValue', items: [['高危', { $: 'data.d' }], ['可疑', { $: 'data.w' }], ['已隔离', { $: 'data.q' }]] },
          { type: 'text', text: { $: 'data.hint' }, tone: 'muted' },
          { type: 'list', items: { $: 'data.items' } },
          { type: 'actions', items: [{ label: '扫一遍下载', action: 'run' }, { label: '刷新', action: 'refresh' }] },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          const out = { d: 0, w: 0, q: 0, hint: zh ? '只看 .sh 和带 shebang 的文件；高危改名隔离，可疑只提醒。' : 'Scripts only.', items: [] }
          let rows = []
          try {
            if (fs.existsSync(SCAN_LOG)) {
              rows = fs.readFileSync(SCAN_LOG, 'utf8').split('\n').filter(Boolean).map((l) => {
                try { return JSON.parse(l) } catch (e) { return null }
              }).filter(Boolean).slice(-60)
            }
          } catch (e) { rows = [] }
          out.d = rows.filter((r) => r.verdict === 'danger').length
          out.w = rows.filter((r) => r.verdict === 'warn').length
          out.q = rows.filter((r) => r.action && r.action.blocked).length
          out.items = rows.slice(-8).reverse().map((r) => {
            const t = r.verdict === 'danger' ? '高危' : r.verdict === 'warn' ? '可疑' : '提示'
            const tail = r.action && r.action.blocked ? '（已隔离）' : ''
            return { title: t + tail + ' ' + String(r.path).split('/').pop(), subtitle: String(r.path), tone: r.verdict === 'danger' ? 'bad' : r.verdict === 'warn' ? 'warn' : undefined }
          })
          emit(out)
        }
        pull()
        const timer = setInterval(pull, 60_000)
        return () => clearInterval(timer)
      },
      actions: {
        run: () => {
          try {
            const out = execFileSync('python3', [SCAN, 'scan', SCAN_DL, '--apply', '--json'], { encoding: 'utf8', timeout: 30_000 })
            const rows = JSON.parse(out || '[]')
            const bad = rows.filter((r) => r.verdict === 'danger').length
            const warn = rows.filter((r) => r.verdict === 'warn').length
            return { toast: '扫了 ' + rows.length + ' 个：高危 ' + bad + '、可疑 ' + warn, refresh: true }
          } catch (e) {
            return { toast: '扫描器没跑起来（' + String(e.message).slice(0, 30) + '）' }
          }
        },
        refresh: () => ({ refresh: true }),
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

    // 长期记忆：有多少、最近记得什么、哪些快淡没了、还挂着什么
    ctx.dshGo.panel('memory', {
      view: () => ({
        v: 2,
        type: 'stack',
        title: '长期记忆',
        children: [
          { type: 'keyValue', items: [['记忆', { $: 'data.total' }], ['待办', { $: 'data.open' }], ['快淡没', { $: 'data.fading' }]] },
          { type: 'text', text: { $: 'data.hint' }, tone: 'muted' },
          { type: 'text', text: { $: 'data.sec1' } },
          { type: 'list', items: { $: 'data.recent' } },
          { type: 'text', text: { $: 'data.sec2' } },
          { type: 'list', items: { $: 'data.threads' } },
          { type: 'actions', items: [{ label: '召回这个话题', action: 'recall' }, { label: '刷新', action: 'refresh' }] },
        ],
      }),
      data: (scope, emit, caps) => {
        const zh = !String(caps.locale).startsWith('en')
        const pull = () => {
          const out = {
            total: 0, open: 0, fading: 0,
            hint: zh ? 'S1/S2 只占位不显示正文；过期 drop: 的条目自动跳过。' : 'Tiered entries stay hidden.',
            sec1: zh ? '最近的重量级' : 'Top memories', sec2: zh ? '还挂着的' : 'Open threads',
            recent: [], threads: [],
          }
          try {
            const db = new DatabaseSync(MEM_DB, { readOnly: true })
            out.total = db.prepare('SELECT COUNT(*) c FROM memory').get().c
            out.open = db.prepare("SELECT COUNT(*) c FROM thread WHERE status = 'open'").get().c
            try { out.fading = db.prepare(FADING_SQL).get().c } catch (e) { out.fading = '—' }
            const rows = db.prepare('SELECT kind, body, weight, sensitivity_tier, tags FROM memory ORDER BY weight DESC, id DESC LIMIT 20').all()
            out.recent = rows.filter((r) => !expired(r.tags)).slice(0, 6).map((r) => {
              const t = r.sensitivity_tier || 'S0'
              if (t !== 'S0') return { title: '[' + r.kind + '] [' + t + ']', subtitle: zh ? '谨慎内容，正文不进界面' : 'hidden', tone: 'warn' }
              return { title: '[' + r.kind + '] w' + r.weight, subtitle: String(r.body).slice(0, 60) }
            })
            out.threads = db.prepare("SELECT title, due_at FROM thread WHERE status = 'open' ORDER BY id").all()
              .map((t) => ({ title: String(t.title).slice(0, 40), subtitle: t.due_at ? (zh ? t.due_at + ' 到期' : 'due ' + t.due_at) : undefined }))
            db.close()
          } catch (e) {
            out.hint = zh ? '记忆库读不到：' + MEM_DB : 'memory db unreadable'
          }
          emit(out)
        }
        pull()
        const timer = setInterval(pull, 60_000)
        return () => clearInterval(timer)
      },
      actions: {
        recall: () => ({ insert: 'python3 ' + MEMO + ' recall ', toast: '补上话题再发' }),
        refresh: () => ({ refresh: true }),
      },
    })

  })
}