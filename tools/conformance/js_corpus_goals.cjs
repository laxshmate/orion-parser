// How the pinned references read each JavaScript file of the public projects (js_corpus.py cases).
//   node js_corpus_goals.cjs <files.json>      files.json: [source, ...]
// Prints a JSON list: {script, module, returnScript, jsx, error}; the booleans say whether acorn 8.14.1
// (ecmaVersion 2024) accepts the file as a script, as a module, as a script with a top-level `return`, and whether
// tsc 5.9.3 reads it as TSX without a syntax diagnostic and finds JSX in it.
'use strict';
const fs = require('node:fs');
const acorn = require('acorn');
const ts = require('typescript');
if (acorn.version !== '8.14.1' || ts.version !== '5.9.3') throw new Error('reference versions');

function accepts(source, sourceType, extra) {
  try {
    acorn.parse(source, {ecmaVersion: 2024, sourceType, allowHashBang: true, ...extra});
    return null;
  } catch (e) {
    return String(e.message);
  }
}
function hasJsx(source) {
  const file = ts.createSourceFile('x.tsx', source, ts.ScriptTarget.ESNext, true);
  if (file.parseDiagnostics.length) return false;
  let found = false;
  (function visit(node) {
    if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node) || ts.isJsxFragment(node)) found = true;
    else if (!found) ts.forEachChild(node, visit);
  })(file);
  return found;
}

const files = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
process.stdout.write(JSON.stringify(files.map(source => {
  const script = accepts(source, 'script');
  const module = accepts(source, 'module');
  return {
    script: script === null,
    module: module === null,
    returnScript: script !== null && accepts(source, 'script', {allowReturnOutsideFunction: true}) === null,
    jsx: script !== null && module !== null && hasJsx(source),
    error: script === null || module === null ? null : script,
  };
})));
