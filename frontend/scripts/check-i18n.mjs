#!/usr/bin/env node
/**
 * Vérifie la complétude du dictionnaire anglais (src/lib/i18n.en.ts).
 *
 * 1. Tout littéral passé à tr('...') ou tf('...', ...) doit exister dans EN.
 * 2. Toute clé de EN doit correspondre à un littéral présent dans le code source
 *    (détecte les fautes de frappe / accents / apostrophes dans les clés).
 *
 * Usage : node scripts/check-i18n.mjs   (ou npm run i18n:check)
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const srcDir = join(here, '..', 'src');
const enFile = join(srcDir, 'lib', 'i18n.en.ts');

function walk(dir, acc = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    const st = statSync(full);
    if (st.isDirectory()) walk(full, acc);
    else if (/\.(ts|tsx)$/.test(name)) acc.push(full);
  }
  return acc;
}

function unescapeJs(raw) {
  return raw
    .replace(/\\\\/g, '\\')
    .replace(/\\'/g, "'")
    .replace(/\\"/g, '"')
    .replace(/\\n/g, '\n')
    .replace(/\\t/g, '\t');
}

const files = walk(srcDir).filter((f) => f !== enFile);
const literals = new Set();
const referenced = new Map(); // key -> file

for (const file of files) {
  const text = readFileSync(file, 'utf8');
  // Tous les littéraux '...' et "..." (hors gabarits `...`).
  const litRe = /'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"/g;
  let m;
  while ((m = litRe.exec(text)) !== null) {
    const raw = m[1] !== undefined ? m[1] : m[2];
    literals.add(unescapeJs(raw));
  }
  // Premier argument littéral de tr(...) / tf(...).
  const callRe = /\b(?:tr|tf)\(\s*(?:'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)")/g;
  while ((m = callRe.exec(text)) !== null) {
    const raw = m[1] !== undefined ? m[1] : m[2];
    referenced.set(unescapeJs(raw), file);
  }
}

const enSource = readFileSync(enFile, 'utf8');
// Les clés du dictionnaire sont les propriétés de premier niveau : lignes "  'clé': 'valeur',"
// ou "  \"clé\": 'valeur',". On utilise le parseur de littéraux pour retrouver les clés.
const keyRe = /^\s{2}(?:'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)")\s*:/gm;
const keys = new Set();
let km;
while ((km = keyRe.exec(enSource)) !== null) {
  const raw = km[1] !== undefined ? km[1] : km[2];
  keys.add(unescapeJs(raw));
}

const missing = [...referenced.keys()].filter((k) => !keys.has(k)).sort();
const orphan = [...keys].filter((k) => !literals.has(k)).sort();
const unused = [...keys].filter((k) => !referenced.has(k) && literals.has(k)).sort();

console.log(`i18n: ${keys.size} clés EN, ${referenced.size} appels tr/tf littéraux, ${files.length} fichiers scannés.`);
if (unused.length) {
  console.log(`i18n: ${unused.length} clé(s) EN non référencées directement via tr()/tf() (usage indirect par table : normal) :`);
  for (const k of unused.slice(0, 20)) console.log(`  - ${k}`);
  if (unused.length > 20) console.log(`  ... et ${unused.length - 20} autre(s)`);
}
let failed = false;
if (missing.length) {
  failed = true;
  console.error(`i18n: ${missing.length} littéral(aux) tr()/tf() SANS traduction anglaise :`);
  for (const k of missing) console.error(`  - [${referenced.get(k)}] ${JSON.stringify(k)}`);
}
if (orphan.length) {
  failed = true;
  console.error(`i18n: ${orphan.length} clé(s) EN introuvable(s) comme littéral dans le code (faute de frappe ?) :`);
  for (const k of orphan) console.error(`  - ${JSON.stringify(k)}`);
}
if (failed) process.exit(1);
console.log('i18n: OK');
