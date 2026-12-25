// V8 running a file: node js_scopes_oracle.cjs IN.json OUT.json   (check_js_scopes.py)
// IN: [{source, goal, watched}].  OUT, per case: `pauses` — the scope chain (Inspector `Debugger.paused`) at every
// `debugger` statement: [offset, [[type, names], …]]; `error` — the exception that ended it: {name, message, offset};
// `result` — a script's completion value, what a CommonJS file returns;
// `values` — with `watched` (the source with calls of $enter / $use put in): what `this` / `new.target` was.
'use strict';
const fs = require('node:fs'), vm = require('node:vm'), inspector = require('node:inspector');
const WRAPPER = ['exports', 'require', 'module', '__filename', '__dirname'];
if (process.version !== 'v24.20.0') throw new Error(process.version);

function offsetOf(source, line, column) {
  const breaks = /\r\n|[\n\r\u2028\u2029]/g;
  let start = 0;
  for (let i = 0; i < line; i++) { const m = breaks.exec(source); start = m.index + m[0].length; }
  return start + column;
}
async function run(source, goal, extra) {
  const context = vm.createContext({console, ...extra});
  if (goal === 'module') {
    const module = new vm.SourceTextModule(source, {identifier: 'case.js', context});
    await module.link(async name => {
      const real = await import(name);
      const names = Object.keys(real);
      return new vm.SyntheticModule(names, function () { for (const n of names) this.setExport(n, real[n]); }, {context});
    });
    await module.evaluate();
  } else if (goal === 'commonjs') {
    const module = {exports: {}};
    const f = vm.compileFunction(source, WRAPPER, {filename: 'case.js', parsingContext: context});
    return f.call(module.exports, module.exports, require, module, '/case.js', '/');
  } else return new vm.Script(source, {filename: 'case.js'}).runInContext(context);
}
const plainValue = v => { try { const t = JSON.stringify(v); return t === undefined || t.length > 200 ? null : JSON.parse(t); } catch { return null; } };
function describe(error, source) {
  if (!error || !error.stack) return {name: String(error)};
  const at = /case\.js:(\d+):(\d+)/.exec(error.stack.replace(/^case\.js:\d+[^]*?\n(?=\w*Error)/, ''));
  return {name: error.name, message: error.message, offset: at ? offsetOf(source, at[1] - 1, at[2] - 1) : null};
}
(async () => {
  const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const out = [];
  const session = new inspector.Session();
  session.connect();
  session.post('Debugger.enable');
  let source = '', pauses = [];
  session.on('Debugger.paused', message => {
    const frame = message.params.callFrames[0];
    const chain = frame.scopeChain.filter(s => s.type !== 'global').map(s => {
      let names = [];
      session.post('Runtime.getProperties', {objectId: s.object.objectId, ownProperties: true},
                   (error, r) => { names = r.result.map(p => p.name); });
      return [s.type, names.sort()];
    });
    pauses.push([offsetOf(source, frame.location.lineNumber, frame.location.columnNumber), chain]);
  });
  for (const c of cases) {
    source = c.source; pauses = [];
    const row = {error: null};
    try { row.result = plainValue(await run(c.source, c.goal, {})); } catch (e) { row.error = describe(e, c.source); }
    row.pauses = pauses;
    if (c.watched) {
      const seen = new Map(), entered = {}, used = {};
      const id = v => { if (!seen.has(v)) seen.set(v, seen.size); return seen.get(v); };
      const note = table => (k, v) => { (table[k] ||= new Set()).add(id(v)); return v; };
      source = c.watched;
      try { await run(c.watched, c.goal, {$enter: note(entered), $use: note(used)}); } catch (e) { row.watchedError = describe(e, c.watched); }
      const plain = t => Object.fromEntries(Object.entries(t).map(([k, v]) => [k, [...v]]));
      row.values = {entered: plain(entered), used: plain(used)};
    }
    out.push(row);
  }
  session.disconnect();
  fs.writeFileSync(process.argv[3], JSON.stringify(out));
})();
