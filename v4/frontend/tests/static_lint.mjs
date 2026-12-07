import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve('src')
const FORBIDDEN_PATTERNS = [
  { name: 'dangerouslySetInnerHTML', re: /\bdangerouslySetInnerHTML\b/ },
  { name: 'document.write', re: /\bdocument\.write\s*\(/ },
  { name: 'raw innerHTML assignment', re: /\.innerHTML\s*=/ },
  { name: 'eval call', re: /\beval\s*\(/ },
]

function walk(dir) {
  const out = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name)
    if (entry.isDirectory()) out.push(...walk(p))
    else if (/\.(js|jsx|mjs|ts|tsx)$/.test(entry.name)) out.push(p)
  }
  return out
}

const files = walk(SRC_DIR)
const failures = []
for (const file of files) {
  const text = fs.readFileSync(file, 'utf8')
  for (const rule of FORBIDDEN_PATTERNS) {
    if (rule.re.test(text)) {
      failures.push(`${path.relative(process.cwd(), file)}: forbidden ${rule.name}`)
    }
  }
}

if (failures.length) {
  console.error('Static lint failed:\n' + failures.join('\n'))
  process.exit(1)
}
console.log(`Static lint passed across ${files.length} frontend source files.`)
