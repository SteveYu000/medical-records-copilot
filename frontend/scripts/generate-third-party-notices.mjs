// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors
// SPDX-License-Identifier: AGPL-3.0-only
import { createHash } from 'node:crypto'
import { readdir, readFile, mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const defaultFrontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const order = (a, b) => a < b ? -1 : a > b ? 1 : 0
const sha256 = value => createHash('sha256').update(value).digest('hex')
const normalizedText = value => value.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')
const legalFilename = name => /^(?:licen[cs]e|copying|notice)(?:$|[._-])/i.test(name)
  || /^third[\s_.-]*party.*(?:notice|licen[cs]e)/i.test(name)

async function optionalFile(filename) {
  try { return await readFile(filename, 'utf8') }
  catch (error) { if (error.code === 'ENOENT') return null; throw error }
}

function publicUrl(value) {
  if (typeof value !== 'string') return null
  try {
    const url = new URL(value.replace(/^git\+/, ''))
    url.username = ''; url.password = ''; url.search = ''; url.hash = ''
    return url.toString()
  } catch { return value }
}

function packageName(lockPath) { return lockPath.split('node_modules/').at(-1) }

function packageDirectory(frontendRoot, lockPath) {
  const absolute = path.resolve(frontendRoot, lockPath)
  const relative = path.relative(frontendRoot, absolute)
  if (!lockPath.startsWith('node_modules/') || !relative.startsWith(`node_modules${path.sep}`) || path.isAbsolute(relative)) {
    throw new Error(`Unsupported package path outside node_modules: ${lockPath}`)
  }
  return absolute
}

async function legalFiles(directory, frontendRoot) {
  const result = []
  async function visit(current) {
    const entries = await readdir(current, { withFileTypes: true })
    entries.sort((a, b) => order(a.name, b.name))
    for (const entry of entries) {
      const filename = path.join(current, entry.name)
      // Dependencies have their own lockfile entries. Do not follow symlinks.
      if (entry.isDirectory() && !['node_modules', '.git'].includes(entry.name)) await visit(filename)
      else if (entry.isFile() && legalFilename(entry.name)) {
        const text = normalizedText(await readFile(filename, 'utf8'))
        result.push({ path: path.relative(frontendRoot, filename).replaceAll('\\', '/'), sha256: sha256(text), text })
      }
    }
  }
  await visit(directory)
  return result
}

function relatedPackage(name) {
  if (name.startsWith('@esbuild/')) return 'esbuild'
  if (name.startsWith('@rollup/rollup-')) return 'rollup'
  return null
}

async function supplementalFiles(frontendRoot) {
  const directory = path.join(frontendRoot, 'scripts', 'third-party')
  let entries
  try { entries = await readdir(directory, { withFileTypes: true }) }
  catch (error) { if (error.code === 'ENOENT') return []; throw error }
  const result = []
  for (const entry of entries.sort((a, b) => order(a.name, b.name))) {
    if (!entry.isFile() || !entry.name.endsWith('.txt')) continue
    const text = normalizedText(await readFile(path.join(directory, entry.name), 'utf8'))
    result.push({ path: `scripts/third-party/${entry.name}`, sha256: sha256(text), text })
  }
  return result
}

export async function generateThirdPartyNotices({ frontendRoot = defaultFrontendRoot, write = true } = {}) {
  const projectRoot = path.resolve(frontendRoot, '..')
  const projectLegalFiles = []
  for (const [source, filename] of [['LICENSE', 'LICENSE.txt'], ['COPYRIGHT', 'COPYRIGHT.txt']]) {
    const text = await optionalFile(path.join(projectRoot, source))
    if (text === null) throw new Error(`Root ${source} is required before publishing legal downloads`)
    projectLegalFiles.push({ source: `../${source}`, filename, text })
  }
  const lockText = await readFile(path.join(frontendRoot, 'package-lock.json'), 'utf8')
  const lock = JSON.parse(lockText)
  if (!lock.packages || lock.lockfileVersion < 2) throw new Error('An npm lockfile with a packages inventory is required')
  const packages = []
  const warnings = []
  for (const lockPath of Object.keys(lock.packages).filter(Boolean).sort(order)) {
    const locked = lock.packages[lockPath]
    const directory = packageDirectory(frontendRoot, lockPath)
    const name = locked.name || packageName(lockPath)
    const metadataText = await optionalFile(path.join(directory, 'package.json'))
    const metadata = metadataText === null ? null : JSON.parse(metadataText)
    const installed = metadata !== null
    const versionMatches = installed && metadata.version === locked.version
    let files = versionMatches ? await legalFiles(directory, frontendRoot) : []
    let licenseTextSource = files.length ? 'package-files' : 'metadata-only'
    let related = null
    if (!files.length) {
      const tool = relatedPackage(name)
      if (tool) {
        const toolDirectory = path.join(frontendRoot, 'node_modules', tool)
        const toolText = await optionalFile(path.join(toolDirectory, 'package.json'))
        const toolMetadata = toolText === null ? null : JSON.parse(toolText)
        // Platform binaries and their publishing tool must be the same release.
        if (toolMetadata?.version === locked.version) {
          files = await legalFiles(toolDirectory, frontendRoot)
          if (files.length) {
            related = { name: tool, version: toolMetadata.version }
            licenseTextSource = 'related-package-files'
          }
        }
      }
    }
    const notes = []
    if (!installed) notes.push('Package is not installed; bundled license files could not be inspected.')
    else if (!versionMatches) notes.push(`Installed version ${metadata.version} differs from locked version; its legal files are not attributed to the locked release.`)
    if (licenseTextSource === 'metadata-only') {
      notes.push('No license text was collected for this release. The SPDX value below is package metadata, not a reconstructed license or copyright notice.')
      warnings.push(`${name}@${locked.version}: metadata-only${installed ? '' : ' (not installed)'}`)
    }
    const license = typeof locked.license === 'string' ? locked.license : locked.license?.type || 'NOASSERTION'
    const repository = versionMatches ? metadata.repository?.url || metadata.repository : null
    packages.push({
      name, version: locked.version || null, license,
      lockPath, developmentOnly: Boolean(locked.dev), optional: Boolean(locked.optional),
      artifact: publicUrl(locked.resolved), integrity: locked.integrity || null,
      repository: publicUrl(repository),
      installed, installedVersion: metadata?.version || null,
      licenseTextSource, relatedPackage: related,
      // In particular, stackback only publishes MIT metadata, with no LICENSE.
      author: versionMatches ? metadata.author || null : null,
      notes, licenseFiles: files,
    })
  }

  const opusText = await optionalFile(path.join(frontendRoot, 'scripts', 'opus-notices.txt'))
  if (opusText === null) throw new Error('scripts/opus-notices.txt is required to preserve the bundled Opus notices')
  const resources = [{ path: 'scripts/opus-notices.txt', text: normalizedText(opusText) }, ...await supplementalFiles(frontendRoot)]
    .map(resource => ({ ...resource, sha256: sha256(resource.text) }))
  const summary = {
    packages: packages.length,
    installed: packages.filter(item => item.installed).length,
    runtime: packages.filter(item => !item.developmentOnly).length,
    developmentOnly: packages.filter(item => item.developmentOnly).length,
    withLicenseText: packages.filter(item => item.licenseFiles.length).length,
    metadataOnly: packages.filter(item => item.licenseTextSource === 'metadata-only').length,
    missingInstalledPackages: packages.filter(item => !item.installed).length,
    installedVersionMismatches: packages.filter(item => item.installed && item.installedVersion !== item.version).length,
  }
  const manifest = {
    schemaVersion: 1,
    scope: 'All npm lockfile dependencies, including development and optional packages. Supplemental notices cover embedded components and copied resources outside the npm package inventory.',
    lockfileSha256: sha256(normalizedText(lockText)), summary,
    packages, supplementalNotices: resources,
  }
  const sections = [
    'Third-party notices for medical-records-copilot frontend',
    'Generated by scripts/generate-third-party-notices.mjs from package-lock.json and the installed package files. No network lookups are performed.',
    'Third-party components retain their original licenses and copyrights. The project AGPL license does not replace the terms reproduced below. SPDX fields are metadata; missing package or license text is explicitly identified, and this inventory does not assert complete license coverage for those entries.',
    `Inventory: ${summary.packages} packages; ${summary.withLicenseText} with collected legal text; ${summary.metadataOnly} metadata-only; ${summary.missingInstalledPackages} not installed; ${summary.installedVersionMismatches} installed version mismatches.`,
  ]
  for (const item of packages) {
    const lines = [
      '='.repeat(78), `${item.name} ${item.version}`, `SPDX metadata: ${item.license}`,
      `Scope: ${item.developmentOnly ? 'development' : 'runtime'}${item.optional ? ', optional' : ''}`,
      `Lockfile path: ${item.lockPath}`, `Installed: ${item.installed ? item.installedVersion : 'no'}`,
      `License text source: ${item.licenseTextSource}`,
    ]
    if (item.repository) lines.push(`Source repository: ${item.repository}`)
    if (item.artifact) lines.push(`Package artifact: ${item.artifact}`)
    if (item.relatedPackage) lines.push(`Platform component legal text supplied by ${item.relatedPackage.name} ${item.relatedPackage.version}.`)
    if (item.author) lines.push(`Author metadata: ${typeof item.author === 'string' ? item.author : JSON.stringify(item.author)}`)
    lines.push(...item.notes)
    for (const file of item.licenseFiles) lines.push(`\n--- ${file.path} (SHA-256 ${file.sha256}) ---\n`, file.text)
    sections.push(lines.join('\n'))
  }
  for (const resource of resources) sections.push(`${'='.repeat(78)}\nSupplemental original notice: ${resource.path}\nSHA-256: ${resource.sha256}\n\n${resource.text}`)
  const noticeText = `${sections.join('\n\n')}\n`
  const manifestText = `${JSON.stringify(manifest, null, 2)}\n`
  if (write) {
    const publicDirectory = path.join(frontendRoot, 'public')
    await mkdir(publicDirectory, { recursive: true })
    await writeFile(path.join(publicDirectory, 'THIRD_PARTY_NOTICES.txt'), noticeText, 'utf8')
    await writeFile(path.join(publicDirectory, 'third-party-licenses.json'), manifestText, 'utf8')
    for (const file of projectLegalFiles) await writeFile(path.join(publicDirectory, file.filename), file.text, 'utf8')
  }
  return { manifest, noticeText, manifestText, warnings }
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const { manifest, warnings } = await generateThirdPartyNotices()
  console.log(`Generated third-party notices: ${JSON.stringify(manifest.summary)}`)
  for (const warning of warnings) console.warn(warning)
}
