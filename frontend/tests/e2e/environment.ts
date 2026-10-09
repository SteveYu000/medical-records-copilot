import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..')
export const python = process.env.E2E_PYTHON ?? path.join(projectRoot,
  process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
export const environment = {
  ...process.env, DATABASE_URL: process.env.E2E_DATABASE_URL ?? 'sqlite:///../work/e2e.db', STORAGE_ROOT: '../work/e2e-audio',
  ASR_PROVIDER: 'demo', TASK_MODE: 'local', APP_ENV: 'development', COOKIE_SECURE: 'false',
  TEXT_MODEL_PROVIDER: 'template', TEXT_MODEL_TEMPLATE_DELAY_MS: process.env.E2E_TEMPLATE_DELAY_MS ?? '0',
  TRUSTED_ORIGINS: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173',
}
