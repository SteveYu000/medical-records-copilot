// SPDX-License-Identifier: AGPL-3.0-only
// Copyright (C) 2026 SteveYu000, happiness-hash and all contributors

import { createHash } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'

export const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const roots = new Set(['backend', 'frontend', 'scripts', 'LICENSES'])
const excludedDirectories = new Set([
  '.git', '.venv', 'venv', 'node_modules', 'work', 'dist', 'cache', '.cache', 'index',
  'uploads', 'data', 'tmp', 'temp', 'build', 'coverage', '__pycache__', '.pytest_cache',
  '.ruff_cache', '.mypy_cache', '.tox', '.idea', '.vscode', '.codex', '.agents',
  'playwright-report', 'test-results', 'site-packages',
])
const sourceExtensions = new Set([
  '.py', '.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.vue', '.css', '.scss', '.sass',
  '.html', '.mako', '.ps1', '.sh', '.bash', '.bat', '.cmd', '.sql', '.rs', '.c', '.h',
])
const configurationExtensions = new Set(['.toml', '.ini', '.conf', '.cfg', '.yaml', '.yml'])
const localOnly = 'backend/app/modules/pdf分块/父子分块算法（最终)/output/data.jsonl'
const generated = new Set(['frontend/public/source.tar.gz', 'frontend/public/source-manifest.json'])
const legalName = /^(?:licen[cs]e(?:s)?|copying|copyright|notice|third[_-]party[_-]notices|.+-copying)(?:[._-].*)?$/i
const sensitiveName = /(?:^|[._-])(?:secrets?|credentials|tokens?|private[_-]?key|id_rsa|id_ed25519)(?:[._-]|$)/i
const forbiddenExtension = /\.(?:db|sqlite\d*|log|pyc|pyo|pkl|pickle|pem|key|p12|pfx|bak|tmp|tar|gz|zip|7z|pt|safetensors)$/i
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex')
const posix = name => name.split(path.sep).join('/')

function declaredResources(root) {
  const manifest = path.join(root, 'LICENSES', 'resources.json')
  if (!fs.existsSync(manifest)) return new Set()
  const metadata = JSON.parse(fs.readFileSync(manifest, 'utf8'))
  return new Set((metadata.project_resources ?? []).filter(item => item.license !== 'NOASSERTION')
    .map(item => item.path))
}

function permittedFile(relative, resources) {
  const parts = relative.split('/')
  const name = parts.at(-1)
  if (parts.some(part => excludedDirectories.has(part.toLowerCase()))) return false
  if (relative === localOnly || generated.has(relative)) return false
  if (name.startsWith('.env') && name !== '.env.example') return false
  if (forbiddenExtension.test(name)) return false
  if (sensitiveName.test(name)) return false
  if (parts.length === 1) {
    return ['README.md', '.gitignore', '.gitattributes', '.dockerignore', '.env.example'].includes(name) || legalName.test(name)
      || /^compose(?:\.[\w-]+)?\.ya?ml$/.test(name)
  }
  if (!roots.has(parts[0])) return false
  if (name === '.env.example' || name === 'env.template') return true
  if (relative === 'frontend/scripts/opus-notices.txt'
    || relative === 'frontend/public/third-party-licenses.json'
    || relative === 'backend/third-party-licenses.json'
    || /^frontend\/scripts\/third-party\/[^/]+\.txt$/.test(relative)) return true
  const extension = path.extname(name).toLowerCase()
  if (sourceExtensions.has(extension)) return true
  if (parts[0] === 'LICENSES') return ['.txt', '.json', '.license', ''].includes(extension)
  if (legalName.test(name)) return true
  if (name === 'Dockerfile' || name === '.dockerignore') return true
  if (configurationExtensions.has(extension)) return true
  if (/^requirements(?:[.-].+)?\.(?:txt|lock)$/.test(name)) return true
  if (resources.has(relative)) return true
  if (parts.includes('tests') || parts.includes('fixtures') || parts[1] === 'evaluation') {
    return ['.json', '.jsonl', '.txt', '.csv', '.wav', '.ogg', '.webm', '.png', '.svg'].includes(extension)
  }
  return extension === '.json' && /^(?:package(?:-lock)?|tsconfig(?:\.[\w-]+)?|config)\.json$/.test(name)
}

/** Enumerate eligible regular files without Git, following no symlinks or junctions. */
export function enumerateSourceFiles(root = projectRoot, excludedPaths = []) {
  root = fs.realpathSync(root)
  const resources = declaredResources(root)
  const exclusions = new Set(excludedPaths.map(name => posix(path.relative(root, path.resolve(name)))))
  const result = []
  function visit(directory, prefix = '') {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const relative = prefix ? `${prefix}/${entry.name}` : entry.name
      if (entry.isSymbolicLink() || exclusions.has(relative)) continue
      if (entry.isDirectory()) {
        if (excludedDirectories.has(entry.name.toLowerCase())) continue
        if (!prefix && !roots.has(entry.name)) continue
        visit(path.join(directory, entry.name), relative)
      } else if (entry.isFile() && permittedFile(relative, resources)) result.push(relative)
    }
  }
  visit(root)
  return result.sort()
}

function octal(header, start, length, value) {
  header.write(`${value.toString(8).padStart(length - 1, '0')}\0`, start, length, 'ascii')
}

/** Canonicalize portable ustar metadata so the archive does not expose local owners or times. */
function canonicalTar(bytes, aliases) {
  const seen = new Set()
  for (let offset = 0; offset + 512 <= bytes.length;) {
    const header = bytes.subarray(offset, offset + 512)
    if (header.every(byte => byte === 0)) break
    if (![0, 48].includes(header[156])) throw new Error('Source archive contains a non-regular entry')
    const sizeText = header.toString('ascii', 124, 136).replace(/\0.*$/, '').trim()
    if (!/^[0-7]+$/.test(sizeText)) throw new Error('Unsupported tar entry size')
    const size = Number.parseInt(sizeText, 8)
    const alias = header.toString('ascii', 0, 100).replace(/\0.*$/, '').replace(/^\.\//, '')
    const name = aliases.get(alias)
    if (!name || seen.has(alias)) throw new Error('Unexpected source archive entry')
    seen.add(alias)
    // ASCII staging names avoid Windows bsdtar's broken non-ASCII list-file handling.
    // Restore the real UTF-8 path directly in its standard ustar header.
    header.fill(0, 0, 100)
    header.fill(0, 345, 500)
    if (Buffer.byteLength(name) <= 100) header.write(name, 0, 'utf8')
    else {
      let split = name.lastIndexOf('/')
      while (split > 0 && (Buffer.byteLength(name.slice(0, split)) > 155
        || Buffer.byteLength(name.slice(split + 1)) > 100)) split = name.lastIndexOf('/', split - 1)
      if (split <= 0) throw new Error(`Path exceeds portable ustar limits: ${name}`)
      header.write(name.slice(split + 1), 0, 'utf8')
      header.write(name.slice(0, split), 345, 'utf8')
    }
    octal(header, 100, 8, /\.(?:sh|bash)$/.test(name) ? 0o755 : 0o644)
    octal(header, 108, 8, 0)
    octal(header, 116, 8, 0)
    octal(header, 136, 12, 0)
    header.fill(0, 265, 345)
    header.fill(0, 500, 512)
    header.write('ustar\0', 257, 6, 'ascii')
    header.write('00', 263, 2, 'ascii')
    header.fill(32, 148, 156)
    const checksum = header.reduce((sum, byte) => sum + byte, 0)
    header.write(`${checksum.toString(8).padStart(6, '0')}\0 `, 148, 8, 'ascii')
    offset += 512 + Math.ceil(size / 512) * 512
    if (offset > bytes.length) throw new Error('Truncated tar entry')
  }
  if (seen.size !== aliases.size) throw new Error('Missing source archive entries')
  return bytes
}

export function packageSource({ root = projectRoot, output } = {}) {
  root = fs.realpathSync(root)
  const archivePath = path.resolve(output ?? path.join(root, 'frontend', 'public', 'source.tar.gz'))
  const manifestPath = path.join(path.dirname(archivePath), 'source-manifest.json')
  const files = enumerateSourceFiles(root, [archivePath, manifestPath])
  if (!files.length) throw new Error('No source files found')
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'medical-records-source-'))
  try {
    const staging = path.join(temporary, 'source')
    fs.mkdirSync(staging)
    const aliases = new Map()
    const manifestFiles = files.map((relative, index) => {
      const original = path.join(root, relative)
      if (!fs.lstatSync(original).isFile()) throw new Error(`Source changed type: ${relative}`)
      const content = fs.readFileSync(original)
      const alias = `file-${String(index).padStart(8, '0')}`
      aliases.set(alias, `./${relative}`)
      const destination = path.join(staging, alias)
      fs.writeFileSync(destination, content)
      return { path: relative, sha256: sha256(content) }
    })
    const listPath = path.join(temporary, 'files.list')
    fs.writeFileSync(listPath, `${[...aliases.keys()].join('\0')}\0`)
    const tarPath = path.join(temporary, 'source.tar')
    const tar = process.platform === 'win32' ? 'tar.exe' : 'tar'
    const result = spawnSync(tar, ['--format=ustar', '-cf', tarPath, '-C', staging,
      '--null', '--no-recursion', '-T', listPath], { encoding: 'utf8', windowsHide: true })
    if (result.error) throw new Error(`Cannot run ${tar}: ${result.error.message}`)
    if (result.status !== 0) throw new Error(`Source archive failed: ${result.stderr.trim()}`)
    const archive = gzipSync(canonicalTar(fs.readFileSync(tarPath), aliases), { level: 9 })
    archive[9] = 255 // The gzip OS byte must not depend on the build host.
    const archiveHash = sha256(archive)
    const manifest = `${JSON.stringify({ format_version: 1, license: 'AGPL-3.0-only',
      archive_sha256: archiveHash, files: manifestFiles }, null, 2)}\n`
    fs.mkdirSync(path.dirname(archivePath), { recursive: true })
    fs.writeFileSync(archivePath, archive)
    fs.writeFileSync(manifestPath, manifest)
    return { archivePath, manifestPath, sha256: archiveHash, files }
  } finally {
    // Delete only the exact temporary directory created by this invocation.
    if (path.dirname(temporary) !== path.resolve(os.tmpdir())
      || !path.basename(temporary).startsWith('medical-records-source-')) {
      throw new Error('Unexpected temporary directory')
    }
    fs.rmSync(temporary, { recursive: true, force: true })
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const args = process.argv.slice(2)
    if (args.length && (args.length !== 2 || args[0] !== '--root')) {
      throw new Error('Usage: node scripts/package-source.mjs [--root PROJECT_ROOT]')
    }
    const result = packageSource({ root: args[1] ?? projectRoot })
    process.stdout.write(`Source archive: ${result.files.length} files; SHA-256 ${result.sha256}\n`)
  } catch (error) {
    process.stderr.write(`${error.message}\n`)
    process.exitCode = 1
  }
}
