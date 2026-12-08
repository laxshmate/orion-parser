// Reference trees for check_ts_ast.py / check_js_ast.py.
//   node estree_oracle.cjs ts <cases.json> <start> <end>
//   node estree_oracle.cjs js <cases.json> <start> <end> [script|module]
// cases.json: [{name, source}]. One JSON line per case on stdout:
//   {i, ok:true, ast, locBad}  /  {i, ok:false, error}
// `loc` is verified against `range` (line breaks \r\n \n \r U+2028 U+2029, columns in UTF-16 units)
// and then stripped to keep the lines small; locBad counts the mismatches (expected 0).
// Tokens and comments are attached as ast.tokens / ast.comments in the typescript-estree shape;
// for acorn they are normalised to the same shape.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const mode = process.argv[2];
const cases = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const start = +process.argv[4], end = Math.min(+process.argv[5], cases.length);
const goal = process.argv[6] || 'script';
const ts = require('typescript');
if (ts.version !== '5.9.3') throw new Error('typescript version ' + ts.version);
const estree = mode === 'ts' ? require('@typescript-eslint/typescript-estree') : null;
const acorn = mode === 'js' ? require('acorn') : null;
if (acorn && acorn.version !== '8.14.1') throw new Error('acorn version ' + acorn.version);

function lineTable(src) {
  const starts = [0];
  const re = /\r\n|[\n\r\u2028\u2029]/g;
  let m;
  while ((m = re.exec(src))) starts.push(m.index + m[0].length);
  return starts;
}
function locOf(starts, off) {
  let lo = 0, hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= off) lo = mid; else hi = mid - 1;
  }
  return {line: lo + 1, column: off - starts[lo]};
}
let locBad = 0, locBadFirst = null;
function checkLoc(starts, node) {
  const l = node.loc, r = node.range;
  if (!l || !r) { locBad++; return; }
  const a = locOf(starts, r[0]), b = locOf(starts, r[1]);
  if (a.line !== l.start.line || a.column !== l.start.column || b.line !== l.end.line || b.column !== l.end.column) {
    locBad++;
    if (!locBadFirst) locBadFirst = {type: node.type, range: r, loc: l};
  }
  delete node.loc;
}
function walk(starts, node) {
  if (Array.isArray(node)) { for (const n of node) walk(starts, n); return; }
  if (node && typeof node === 'object') {
    if (node.range && node.loc) checkLoc(starts, node);
    for (const k of Object.keys(node)) {
      if (k === 'parent') { delete node[k]; continue; }
      const v = node[k];
      if (v && typeof v === 'object') walk(starts, v);
    }
  }
}
function acornKind(t, value, src) {
  const l = t.type.label;
  if (l === 'name') return 'Identifier';
  if (l === 'privateId') return 'PrivateIdentifier';
  if (l === 'num' || l === 'bigint') return 'Numeric';
  if (l === 'string') return 'String';
  if (l === 'regexp') return 'RegularExpression';
  if (l === 'template' || l === '`' || l === '${') return 'Template';
  if (t.type.keyword) return value === 'true' || value === 'false' ? 'Boolean' : value === 'null' ? 'Null' : 'Keyword';
  return 'Punctuator';
}

// JSON cannot carry these: tag them so the checker can rebuild the same values.
function replacer(key, value) {
  if (typeof value === 'bigint') return {$bigint: value.toString()};
  if (value instanceof RegExp) return {$regexp: true};
  if (typeof value === 'number' && !Number.isFinite(value)) return {$number: String(value)};
  if (typeof value === 'number' && value === 0 && 1 / value < 0) return {$number: '-0'};
  return value;
}
const out = process.stdout;
for (let i = start; i < end; i++) {
  const c = cases[i];
  let line, diagnostics = 0, strictError = null;
  try {
    locBad = 0; locBadFirst = null;
    let ast;
    if (mode === 'ts') {
      const sf = ts.createSourceFile(c.name, c.source, ts.ScriptTarget.ESNext, true);
      diagnostics = sf.parseDiagnostics.length;
      const options = {loc: true, range: true, tokens: true, comment: true, filePath: c.name, jsx: /\.(tsx|jsx)$/i.test(c.name), suppressDeprecatedPropertyWarnings: true};
      try {
        ast = estree.parse(c.source, options);
      } catch (e) {
        // typescript-estree adds checks of its own (modifier placement, ...) that tsc reports from the checker.
        if (diagnostics) throw e;
        strictError = String(e && e.message || e).slice(0, 200);
        ast = estree.parse(c.source, {...options, allowInvalidAST: true});
      }
    } else {
      const tokens = [], comments = [];
      ast = acorn.parse(c.source, {ecmaVersion: 2024, sourceType: goal, locations: true, ranges: true,
        allowHashBang: true, allowReturnOutsideFunction: false,
        onToken: t => { if (t.type.label !== 'eof') tokens.push(t); },
        onComment: (block, text, s, e) => comments.push({type: block ? 'Block' : 'Line', value: text, start: s, end: e})});
      ast.tokens = tokens.map(t => ({type: acornKind(t, c.source.slice(t.start, t.end)), value: c.source.slice(t.start, t.end), range: [t.start, t.end], loc: t.loc}));
      ast.comments = comments.map(k => ({type: k.type, value: k.value, range: [k.start, k.end]}));
      ast.__acorn = true;
      delete ast.start; delete ast.end;
      // acorn nodes carry start/end next to range; keep range only
      (function strip(n) {
        if (Array.isArray(n)) { n.forEach(strip); return; }
        if (n && typeof n === 'object') {
          if (n.range && typeof n.start === 'number') { delete n.start; delete n.end; }
          for (const k of Object.keys(n)) if (n[k] && typeof n[k] === 'object') strip(n[k]);
        }
      })(ast);
      delete ast.__acorn;
    }
    const starts = lineTable(c.source);
    walk(starts, ast);
    line = JSON.stringify({i, ok: true, diagnostics, strictError, ast, locBad, locBadFirst}, replacer);
  } catch (e) {
    line = JSON.stringify({i, ok: false, diagnostics, error: String(e && e.message || e).slice(0, 300)});
  }
  out.write(line + '\n');
}
