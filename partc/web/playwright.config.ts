import { defineConfig } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import path from 'node:path'

// One isolated service for this run only. Never access the interactive survey database.
const port = '8126'
const url = 'http://127.0.0.1:' + port
process.env.TEST_STAFF_KEY ??= randomBytes(32).toString('base64url')
process.env.PLAYWRIGHT_BROWSERS_PATH ??= path.resolve('../.local/browsers')
export default defineConfig({
  testDir: './e2e', timeout: 45_000, workers: 1, retries: 0, reporter: 'list',
  use: { baseURL: url, viewport: { width: 1440, height: 960 },
    timezoneId: 'America/New_York', locale: 'zh-CN', reducedMotion: 'reduce' },
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } },
             { name: 'webkit', use: { browserName: 'webkit' } }],
  webServer: {
    cwd: '..', url, reuseExistingServer: false,
    command: '.venv/bin/python -m app.db && exec ./tools/serve.sh',
    env: { PARTC_RUNTIME: 'runtime/tests/' + randomBytes(8).toString('hex'),
      PARTC_PORT: port, PARTC_ADMIN_KEY: process.env.TEST_STAFF_KEY, PARTC_DEV: '0' }
  }
})
