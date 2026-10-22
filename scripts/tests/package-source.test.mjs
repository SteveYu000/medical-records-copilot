// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2026 SteveYu000, happiness-hash and all contributors

import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { enumerateSourceFiles, packageSource } from '../package-source.mjs'

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'medical-source-test-'))
  t.after(() => {
    assert.equal(path.dirname(root), path.resolve(os.tmpdir()))
    assert.ok(path.basename(root).startsWith('medical-source-test-'))
    fs.rmSync(root, { recursive: true, force: true })
  })
  function write(relative, content = 'fixture\n') {
    const target = path.join(root, relative)
    fs.mkdirSync(path.dirname(target), { recursive: true })
    fs.writeFileSync(target, content)
  }
  return { root, write }
}

test('includes source, build inputs, tests, notices and declared resources without Git', t => {
  const { root, write } = fixture(t)
  const resource = 'backend/app/modules/pdf分块/父子分块算法（最终)/output/原创.jsonl'
  write('LICENSES/resources.json', JSON.stringify({ project_resources: [
    { path: resource, license: 'AGPL-3.0-only' },
    { path: 'frontend/public/brand.png', license: 'AGPL-3.0-only' },
  ] }))
  const wanted = ['README.md', 'LICENSE', 'COPYRIGHT', '.gitignore', '.gitattributes', '.dockerignore', '.env.example', 'compose.yml',
    'backend/app/main.py', 'backend/.env.example', 'backend/env.template', 'backend/requirements.lock',
    'backend/app/modules/pdf检索/config.json', 'backend/app/modules/pdf检索/requirements.txt',
    'backend/Dockerfile', 'backend/migrations/script.py.mako', 'backend/evaluation/public_cases.json',
    'frontend/src/App.vue', 'frontend/package.json', 'frontend/package-lock.json', 'frontend/tsconfig.json',
    'frontend/public/THIRD_PARTY_NOTICES.txt', 'frontend/public/libopus-COPYING.txt',
    'frontend/public/pcm-worklet.js', 'frontend/public/brand.png', 'frontend/tests/fixtures/audio.wav',
    'frontend/scripts/opus-notices.txt', 'frontend/scripts/third-party/Feather.txt',
    'frontend/public/third-party-licenses.json', 'backend/third-party-licenses.json',
    'scripts/start-dev.ps1', 'scripts/tests/example.test.mjs', resource]
  wanted.forEach(name => write(name))
  assert.deepEqual(enumerateSourceFiles(root), [...wanted, 'LICENSES/resources.json'].sort())
})

test('excludes secrets, runtime state, unpublished content, generated archives and symlinks', t => {
  const { root, write } = fixture(t)
  write('backend/app/main.py')
  const blocked = ['.env', '.env.production', 'backend/.env', 'backend/.env.local',
    'backend/.env.example.bak', 'backend/app/credentials.json', 'backend/app/private-key.yaml',
    'backend/app/credentials.py', 'backend/app/private-key.js', 'frontend/src/secrets.ts',
    'backend/app/secret.env', 'backend/app/auth.key', 'backend/app/session.sqlite3',
    'backend/app/trace.log', 'backend/app/part.pkl', 'backend/app/__pycache__/model.py',
    'backend/.venv/hidden.py', 'backend/data/input.json', 'backend/work/private.py',
    'backend/app/modules/pdf检索/index/config.json', 'backend/app/modules/pdf检索/uploads/private.txt',
    'backend/app/modules/pdf分块/父子分块算法（最终)/output/data.jsonl',
    'backend/app/modules/pdf分块/父子分块算法（最终)/output/unknown.jsonl',
    'frontend/public/source.tar.gz', 'frontend/public/source-manifest.json', 'frontend/public/unknown.png',
    'frontend/node_modules/leak.js', 'frontend/dist/leak.js', 'frontend/test-results/leak.json',
    'docs/history.md', '.git/config', '.codex/private.py', 'work/private.py']
  blocked.forEach(name => write(name))
  try { fs.symlinkSync(path.join(root, 'backend', 'app', 'main.py'), path.join(root, 'backend', 'linked.py')) }
  catch (error) { if (!['EPERM', 'EACCES'].includes(error.code)) throw error }
  assert.deepEqual(enumerateSourceFiles(root), ['backend/app/main.py'])
})

const tar = process.platform === 'win32' ? 'tar.exe' : 'tar'
const tarAvailable = !spawnSync(tar, ['--version'], { windowsHide: true }).error

test('archive and hash manifest are repeatable and contain the actual working tree', {
  skip: !tarAvailable && 'tar is unavailable',
}, t => {
  const { root, write } = fixture(t)
  write('LICENSE', 'AGPL fixture\n')
  write('frontend/src/App.vue', '<template>当前源码</template>\n')
  write('backend/app/模块/main.py', 'print("working tree")\n')
  write('backend/.env', 'NEVER_DISTRIBUTE=this-secret\n')
  const first = packageSource({ root })
  const archive = fs.readFileSync(first.archivePath)
  const manifest = fs.readFileSync(first.manifestPath, 'utf8')
  const second = packageSource({ root })
  assert.equal(second.sha256, first.sha256)
  assert.deepEqual(fs.readFileSync(second.archivePath), archive)
  assert.equal(fs.readFileSync(second.manifestPath, 'utf8'), manifest)
  const listing = spawnSync(tar, ['-tzf', second.archivePath], { encoding: 'utf8', windowsHide: true })
  assert.equal(listing.status, 0, listing.stderr)
  assert.deepEqual(listing.stdout.trim().split(/\r?\n/).sort(), first.files.map(name => `./${name}`).sort())
  const contents = spawnSync(tar, ['-xOzf', second.archivePath, './frontend/src/App.vue'], {
    encoding: 'utf8', windowsHide: true,
  })
  assert.equal(contents.status, 0, contents.stderr)
  assert.equal(contents.stdout, '<template>当前源码</template>\n')
  write('backend/app/模块/main.py', 'print("changed source")\n')
  assert.notEqual(packageSource({ root }).sha256, first.sha256)
})
