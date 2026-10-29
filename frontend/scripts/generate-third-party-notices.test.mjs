// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors
// SPDX-License-Identifier: AGPL-3.0-only
import assert from 'node:assert/strict'
import { mkdtemp, mkdir, readFile, writeFile, rm } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { generateThirdPartyNotices } from './generate-third-party-notices.mjs'

async function fixture(t, packages, installed) {
  const workspace = await mkdtemp(path.join(os.tmpdir(), 'copilot-license-test-'))
  const root = path.join(workspace, 'frontend')
  t.after(() => rm(workspace, { recursive: true, force: true }))
  await writeFile(path.join(workspace, 'LICENSE'), 'Test fixture license text\n')
  await writeFile(path.join(workspace, 'COPYRIGHT'), 'Test fixture copyright text\n')
  await mkdir(path.join(root, 'scripts'), { recursive: true })
  await writeFile(path.join(root, 'scripts', 'opus-notices.txt'), 'Original Opus copyright\r\nComplete conditions\r\n')
  await writeFile(path.join(root, 'package-lock.json'), JSON.stringify({ lockfileVersion: 3, packages: { '': {}, ...packages } }))
  for (const [name, files] of Object.entries(installed)) {
    for (const [filename, text] of Object.entries(files)) {
      const target = path.join(root, 'node_modules', name, filename)
      await mkdir(path.dirname(target), { recursive: true })
      await writeFile(target, text)
    }
  }
  return root
}

test('keeps complete legal texts and supplemental resources with deterministic output', async t => {
  const root = await fixture(t, { 'node_modules/tool': { version: '1.0.0', license: 'Apache-2.0', resolved: 'https://example.org/tool.tgz' } }, {
    tool: { 'package.json': '{"name":"tool","version":"1.0.0"}', LICENSE: 'Full license\r\nSecond line\r\n', NOTICE: 'Copyright original author\n', 'ThirdPartyNoticeText.txt': 'Embedded library notice\n', 'nested/COPYING': 'Nested legal text\n' },
  })
  await mkdir(path.join(root, 'scripts', 'third-party'))
  await writeFile(path.join(root, 'scripts', 'third-party', 'runtime.txt'), 'Runtime legal terms\n')
  const first = await generateThirdPartyNotices({ frontendRoot: root, write: false })
  const second = await generateThirdPartyNotices({ frontendRoot: root, write: false })
  assert.equal(first.noticeText, second.noticeText)
  assert.equal(first.manifestText, second.manifestText)
  assert.equal(first.manifest.packages[0].licenseFiles.length, 4)
  assert.match(first.noticeText, /Full license\nSecond line\n/)
  assert.match(first.noticeText, /Embedded library notice/)
  assert.match(first.noticeText, /Original Opus copyright\nComplete conditions/)
  assert.match(first.noticeText, /Runtime legal terms/)
  assert.equal(first.manifest.summary.metadataOnly, 0)
})

test('reports missing and metadata-only packages without fabricating a license', async t => {
  const root = await fixture(t, {
    'node_modules/stackback': { version: '0.0.2', license: 'MIT', dev: true },
    'node_modules/missing': { version: '1.2.3', license: 'MIT', optional: true },
  }, { stackback: { 'package.json': '{"name":"stackback","version":"0.0.2","license":"MIT","author":"Roman Shtylman"}' } })
  const result = await generateThirdPartyNotices({ frontendRoot: root, write: false })
  assert.equal(result.manifest.summary.metadataOnly, 2)
  assert.equal(result.manifest.summary.missingInstalledPackages, 1)
  assert.equal(result.manifest.packages.find(item => item.name === 'stackback').author, 'Roman Shtylman')
  assert.match(result.noticeText, /not a reconstructed license or copyright notice/)
  assert.doesNotMatch(result.noticeText, /Copyright.*Roman Shtylman/)
})

test('uses matching publishing tool licenses for platform binaries and rejects mismatched releases', async t => {
  const root = await fixture(t, {
    'node_modules/@esbuild/linux-x64': { version: '1.0.0', license: 'MIT', optional: true },
    'node_modules/@rollup/rollup-linux-x64-gnu': { version: '2.0.0', license: 'MIT', optional: true },
  }, {
    esbuild: { 'package.json': '{"name":"esbuild","version":"1.0.0"}', 'LICENSE.md': 'Actual esbuild terms\n' },
    rollup: { 'package.json': '{"name":"rollup","version":"3.0.0"}', 'LICENSE.md': 'Different release terms\n' },
  })
  const { manifest } = await generateThirdPartyNotices({ frontendRoot: root, write: false })
  assert.equal(manifest.packages[0].licenseTextSource, 'related-package-files')
  assert.equal(manifest.packages[0].installed, false)
  assert.equal(manifest.packages[0].licenseFiles[0].path, 'node_modules/esbuild/LICENSE.md')
  assert.equal(manifest.packages[1].licenseTextSource, 'metadata-only')
})

test('does not attribute legal files from a different installed package version', async t => {
  const root = await fixture(t, { 'node_modules/tool': { version: '1.0.0', license: 'MIT' } }, {
    tool: { 'package.json': '{"name":"tool","version":"2.0.0"}', LICENSE: 'Wrong release terms' },
  })
  const { manifest, noticeText } = await generateThirdPartyNotices({ frontendRoot: root, write: false })
  assert.equal(manifest.summary.installedVersionMismatches, 1)
  assert.equal(manifest.packages[0].licenseFiles.length, 0)
  assert.doesNotMatch(noticeText, /Wrong release terms/)
})

test('writes both distributable outputs and rejects lockfile paths escaping node_modules', async t => {
  const root = await fixture(t, {}, {})
  const result = await generateThirdPartyNotices({ frontendRoot: root })
  assert.equal(await readFile(path.join(root, 'public', 'THIRD_PARTY_NOTICES.txt'), 'utf8'), result.noticeText)
  assert.equal(await readFile(path.join(root, 'public', 'third-party-licenses.json'), 'utf8'), result.manifestText)
  assert.equal(await readFile(path.join(root, 'public', 'LICENSE.txt'), 'utf8'), 'Test fixture license text\n')
  assert.equal(await readFile(path.join(root, 'public', 'COPYRIGHT.txt'), 'utf8'), 'Test fixture copyright text\n')
  await writeFile(path.join(root, 'package-lock.json'), JSON.stringify({ lockfileVersion: 3, packages: { 'node_modules/../scripts': { version: '1' } } }))
  await assert.rejects(generateThirdPartyNotices({ frontendRoot: root, write: false }), /outside node_modules/)
})

test('requires the real project license instead of fabricating legal downloads', async t => {
  const root = await fixture(t, {}, {})
  await rm(path.join(root, '..', 'LICENSE'))
  await assert.rejects(generateThirdPartyNotices({ frontendRoot: root, write: false }), /Root LICENSE is required/)
})
