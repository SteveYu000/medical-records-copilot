// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..')
export const python = process.env.E2E_PYTHON ?? path.join(projectRoot,
  process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')
export const environment = {
  ...process.env, DATABASE_URL: process.env.E2E_DATABASE_URL ?? 'sqlite:///../work/e2e.db',
  STORAGE_ROOT: process.env.E2E_STORAGE_ROOT ?? '../work/e2e-audio',
  ASR_PROVIDER: 'demo', TASK_MODE: 'local', APP_ENV: 'development', COOKIE_SECURE: 'false',
  TEXT_MODEL_PROVIDER: 'http', TEXT_MODEL_PROTOCOL: 'responses', TEXT_MODEL_NAME: 'ui-test-fixture',
  TEXT_MODEL_BASE_URL: `http://127.0.0.1:${process.env.E2E_MODEL_PORT ?? '8039'}`,
  TEXT_MODEL_API_KEY: 'test-only', TEXT_MODEL_TRUST_ENV: 'false', TEXT_MODEL_REASONING_EFFORT: 'none',
  COMPLETION_LOCAL_ENABLED: 'false', COMPLETION_CORPUS_ENABLED: 'false',
  PDF_RETRIEVAL_URL: '', REASONABLENESS_WEB_ENABLE: 'false', CACHE_ENABLED: 'false',
  DOCUMENT_NORMALIZATION_ENABLED: 'true', DOCUMENT_NORMALIZATION_WEB_ENABLED: 'false',
  TRUSTED_ORIGINS: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173',
}
