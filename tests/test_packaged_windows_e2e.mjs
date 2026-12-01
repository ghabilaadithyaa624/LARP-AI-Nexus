import { spawn } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import readline from 'node:readline'
import { fileURLToPath } from 'node:url'
import { chromium } from '../apps/desktop/node_modules/playwright/index.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(__dirname, '..')
const RELEASE_DIR = path.join(REPO_ROOT, 'release')
const SIDECAR_EXE = path.join(RELEASE_DIR, 'larp-nexus-backend.exe')
const VITE_BIN = path.join(REPO_ROOT, 'apps', 'desktop', 'node_modules', 'vite', 'bin', 'vite.js')

const NAV_LABELS = [
  'Command Centre',
  'Intelligence Council',
  'Live Operations',
  'Corporation Connection',
  'Research Laboratory',
  'Model Arena',
  'Failure Intelligence',
  'Engineering Skill Factory',
  'Organizational Brain',
  'Training Laboratory',
  'Improvement Proposals',
  'Approvals & Security',
  'Hardware Monitor',
  'Settings',
]

function assert(cond, msg) {
  if (!cond) {
    throw new Error(`E2E Assertion Failed: ${msg}`)
  }
}

async function startFrozenSidecar(dataDir, token) {
  assert(fs.existsSync(SIDECAR_EXE), `Missing frozen sidecar: ${SIDECAR_EXE}`)
  const child = spawn(SIDECAR_EXE, [], {
    cwd: REPO_ROOT,
    stdio: ['pipe', 'pipe', 'pipe'],
    env: {
      ...process.env,
      NEXUS_API_TOKEN: token,
      NEXUS_DATA_DIR: dataDir,
      NEXUS_DEV_ORIGIN: 'http://127.0.0.1:1421',
      NEXUS_PORT: '0',
      NEXUS_PARENT_PID: String(process.pid),
      NEXUS_SHUTDOWN_ON_EOF: '1',
      NEXUS_ALLOW_MULTI_INSTANCE: '1',
    },
  })

  const ready = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Sidecar startup timed out after 45s')), 45000)
    const rl = readline.createInterface({ input: child.stdout })
    let stderrBuf = ''
    child.stderr.on('data', d => {
      stderrBuf += d.toString('utf8')
    })
    rl.on('line', line => {
      if (line.startsWith('NEXUS_READY ')) {
        clearTimeout(timer)
        rl.close()
        resolve(JSON.parse(line.slice('NEXUS_READY '.length)))
      }
    })
    child.on('exit', code => {
      clearTimeout(timer)
      reject(new Error(`Sidecar exited early (${code}): ${stderrBuf}`))
    })
  })
  return { child, port: ready.port }
}

async function startVite(apiUrl, token) {
  const vite = spawn(process.execPath, [VITE_BIN, '--host', '127.0.0.1', '--port', '1421', '--strictPort'], {
    cwd: path.join(REPO_ROOT, 'apps', 'desktop'),
    stdio: ['ignore', 'pipe', 'pipe'],
    env: {
      ...process.env,
      VITE_NEXUS_API_URL: apiUrl,
      VITE_NEXUS_DEV_TOKEN: token,
    },
  })
  let viteLogs = ''
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`Vite startup timed out after 30s: ${viteLogs}`)), 30000)
    const onData = chunk => {
      const text = chunk.toString('utf8').replace(/\x1b\[[0-9;]*m/g, '')
      viteLogs += text
      if (text.includes('127.0.0.1:1421')) {
        clearTimeout(timer)
        resolve()
      }
    }
    vite.stdout.on('data', onData)
    vite.stderr.on('data', onData)
    vite.on('exit', code => {
      clearTimeout(timer)
      reject(new Error(`Vite exited early (${code}): ${viteLogs}`))
    })
  })
  return vite
}

async function launchBrowser() {
  for (const opts of [{ channel: 'msedge', headless: true }, { headless: true }]) {
    try {
      return await chromium.launch(opts)
    } catch {
      // try next available browser runtime
    }
  }
  throw new Error('Could not launch Playwright Chromium or Microsoft Edge.')
}

async function main() {
  const token = crypto.randomBytes(32).toString('hex')
  const prodDataDir = path.join(os.homedir(), 'AppData', 'Local', 'LARP', 'LARP AI Nexus')
  assert(fs.existsSync(path.join(prodDataDir, 'nexus.sqlite3')), `Missing production Nexus DB in ${prodDataDir}`)

  const { child: sidecar, port } = await startFrozenSidecar(prodDataDir, token)
  const apiUrl = `http://127.0.0.1:${port}`
  let vite = null
  let browser = null

  try {
    const unauthRes = await fetch(`${apiUrl}/api/health`)
    assert(unauthRes.status === 401, `Expected unauthenticated /api/health 401, got ${unauthRes.status}`)
    const authRes = await fetch(`${apiUrl}/api/nexus/overview`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    assert(authRes.status === 200, `Expected authenticated /api/nexus/overview 200, got ${authRes.status}`)

    vite = await startVite(apiUrl, token)
    browser = await launchBrowser()
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })

    const consoleErrors = []
    const pageErrors = []
    const badResponses = []
    page.on('console', msg => {
      if (msg.type() === 'error') consoleErrors.push(`${msg.text()} @${msg.location()?.url || ''}`)
    })
    page.on('requestfailed', req => {
      badResponses.push(`REQFAIL:${req.url()}:${req.failure()?.errorText || ''}`)
    })
    page.on('pageerror', err => pageErrors.push(String(err)))
    page.on('response', resp => {
      if (resp.status() >= 400) {
        badResponses.push(`${resp.status()} ${resp.url()}`)
      }
    })

    await page.goto('http://127.0.0.1:1421', { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('aside button', { timeout: 20000 })
    await page.waitForSelector('main h1', { timeout: 20000 })

    for (const label of NAV_LABELS) {
      const btn = page.locator('aside button', { hasText: label }).first()
      await btn.waitFor({ state: 'visible', timeout: 8000 })
      await btn.click()
      await page.waitForTimeout(250)
      const h1Text = (await page.locator('main h1').first().textContent())?.trim() || ''
      assert(h1Text.length > 0, `Empty page title on navigation to "${label}"`)
    }

    assert(consoleErrors.length === 0, `Console errors observed: ${consoleErrors.join(' | ')} | badResponses: ${badResponses.join(' | ')}`)
    assert(pageErrors.length === 0, `Uncaught page errors observed: ${pageErrors.join(' | ')}`)
    assert(badResponses.length === 0, `HTTP >=400 responses observed: ${badResponses.join(' | ')}`)
    console.log(
      JSON.stringify({
        ok: true,
        sidecar_port: port,
        pages_verified: NAV_LABELS.length,
        console_errors: 0,
        page_errors: 0,
        bad_responses: 0,
      }),
    )
  } finally {
    if (browser) await browser.close()
    if (vite && !vite.killed) vite.kill()
    try {
      sidecar.stdin.end()
    } catch {
      // ignore
    }
    await new Promise(resolve => {
      const t = setTimeout(() => {
        sidecar.kill()
        resolve()
      }, 8000)
      sidecar.once('exit', () => {
        clearTimeout(t)
        resolve()
      })
    })
  }
}

main().catch(err => {
  console.error(err)
  process.exit(1)
})
