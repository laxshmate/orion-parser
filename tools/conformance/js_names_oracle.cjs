// The reference answers of check_js_names.py (docs/specs/javascript-property-graph-spec.md §15.2).
//
//   node js_names_oracle.cjs scan  IN.json OUT.json     acorn 8.14.1 + eslint-scope 9.1.2
//   node js_names_oracle.cjs bytecode IN.json OUT.json  V8's bytecode of the file and of its renamed forms
//   node js_names_oracle.cjs alive IN.json OUT.json     the file with nothing V8 can drop as unreachable
//
// Nothing here uses Orion's code or its tree: identifiers are found in acorn's tree; the graph only says which
// identifiers belong together (`groups`), and V8 says whether that is so.
'use strict';
const fs = require('node:fs'), path = require('node:path');
const {spawnSync} = require('node:child_process');
const [mode, input, output] = process.argv.slice(2);

const acorn = require('acorn');
if (acorn.version !== '8.14.1' || process.version !== 'v24.20.0') throw new Error(acorn.version + ' ' + process.version);

// (the body of a function: Node's wrapper)
const NodeParser = acorn.Parser.extend(Base => class extends Base { get allowNewDotTarget() { return true; } });
function parse(source, goal) {
  const options = {ecmaVersion: 2024, ranges: true, sourceType: goal === 'module' ? 'module' : 'script',
                   allowReturnOutsideFunction: goal === 'commonjs'};
  return (goal === 'commonjs' ? NodeParser : acorn.Parser).parse(source, options);
}
const SKIP = new Set(['type', 'start', 'end', 'range', 'value', 'raw', 'regex', 'bigint', 'directive']);
function children(node) {
  const out = [];
  for (const key of Object.keys(node)) {
    const v = node[key];
    if (key === 'value' ? !(v && typeof v === 'object' && v.type) : SKIP.has(key)) continue;
    if (Array.isArray(v)) { for (const c of v) if (c && c.type) out.push([key, c]); }
    else if (v && typeof v === 'object' && v.type) out.push([key, v]);
  }
  return out;
}
// Every identifier of the file that is a name (a use or a declaration): [node, how it is written].
// how: '' plain; 'short' {a}; 'import' import {a}; 'export' export {a}; 'delete' delete a;
// #a: 'private' its declaration, 'member' o.#a, 'in' #a in o
function identifiers(tree) {
  const out = [], stack = [[tree, null, null]];
  const evals = [], withs = [], exports = [], defaults = [], functions = [], bodies = [], ranges = [];
  while (stack.length) {
    const [node, parent, key] = stack.pop();
    const type = node.type;
    if (type === 'Identifier') {
      let how = '';
      if (parent) {
        const p = parent.type;
        if ((p === 'MemberExpression' && key === 'property' || p === 'PropertyDefinition' && key === 'key' ||
             p === 'MethodDefinition' && key === 'key') && !parent.computed) continue;
        if (p === 'Property' && key === 'key' && !parent.computed) continue;      // {a}: seen as the value
        if (p === 'LabeledStatement' && key === 'label' || p === 'BreakStatement' || p === 'ContinueStatement' ||
            p === 'MetaProperty' || p === 'ExportAllDeclaration') continue;
        if (p === 'Property' && parent.shorthand && key === 'value') how = 'short';
        if (p === 'AssignmentPattern' && key === 'left' && parent.$short) how = 'short';
        if (p === 'ImportSpecifier') { if (key === 'imported') continue; how = parent.imported.start === parent.local.start ? 'import' : ''; }
        if (p === 'ExportSpecifier') {
          if (key === 'exported' || parent.$source) continue;
          how = parent.exported.start === parent.local.start ? 'export' : 'exported';
        }
        if (p === 'UnaryExpression' && parent.operator === 'delete') how = 'delete';
        if (p === 'RestElement' || p === 'VariableDeclarator' && parent.$head) how = 'bare';     // no `= value` here
      }
      out.push([node, how]);
      continue;
    }
    // where a name declared in the node can be seen
    if (/^(BlockStatement|For|CatchClause|Class(Decl|Expr)|Program|Function|Arrow|Method|StaticBlock)/.test(type)) ranges.push([node.start, node.end]);
    if (type === 'Property' && (node.method || node.kind !== 'init')) ranges.push([node.start, node.end]);
    if (type === 'Program') ranges.push([0, node.end]);
    if (type === 'SwitchStatement') ranges.push([node.discriminant.end, node.end]);
    if (type === 'PrivateIdentifier') {
      out.push([node, parent.type === 'MemberExpression' ? 'member' : parent.type === 'BinaryExpression' ? 'in' : 'private']);
      continue;
    }
    if (type === 'Property' && node.shorthand && node.value.type === 'AssignmentPattern') node.value.$short = true;
    if (/^For(In|Of)Statement$/.test(type) && node.left.type === 'VariableDeclaration' && !node.left.declarations[0].init)
      node.left.declarations[0].$head = true;
    if (type === 'ExportNamedDeclaration' && node.source) for (const s of node.specifiers) s.$source = true;
    if (type === 'ExportNamedDeclaration' && node.declaration) exports.push(node);
    if (type === 'ExportDefaultDeclaration' && !(/Declaration$/.test(node.declaration.type) && node.declaration.id))
      defaults.push(/Declaration$/.test(node.declaration.type) ? node.declaration.start : node.start);
    if (type === 'FunctionDeclaration' && node.id) functions.push([node, parent.type === 'IfStatement']);
    if ((type === 'FunctionExpression' || type === 'FunctionDeclaration')) {
      let at = node.body.start + 1;                       // behind the directives
      for (const s of node.body.body) { if (!s.directive) break; at = s.end; }
      bodies.push([at, node.end]);
    }
    if (type === 'WithStatement') withs.push(node);
    if (type === 'CallExpression' && node.callee.type === 'Identifier' && node.callee.name === 'eval' && !node.optional)
      evals.push(node.callee.start);
    for (const [k, c] of children(node)) if (!(node.type === 'Property' && node.shorthand && k === 'key')) stack.push([c, node, k]);
  }
  return {names: out, evals, withs, exports, defaults, functions, bodies, ranges};
}

function scan(cases) {
  const eslintScope = require('eslint-scope');
  const version = require('eslint-scope/package.json').version;
  if (version !== '9.1.2') throw new Error('eslint-scope ' + version);
  return cases.map(c => {
    let tree, goal = c.goal === 'module' || c.goal === 'commonjs' ? c.goal : 'script';
    try { tree = parse(c.source, goal); } catch (e) {
      if (c.goal !== 'auto') return {ok: false, error: String(e.message)};
      try { goal = 'module'; tree = parse(c.source, goal); } catch { return {ok: false, error: String(e.message)}; }
    }
    const found = identifiers(tree);
    const out = {ok: true, goal, names: found.names.map(([n, how]) => [n.start, n.end, n.name, how]),
                 defaults: found.defaults, ranges: found.ranges, evals: found.evals.length, withs: found.withs.length};
    try {
      // optimistic: names are resolved through `with` and to the global scope's `var`s; ignoreEval: as if a direct
      // eval added nothing.  Both are the static answer; what eval / with can change is asked of V8.
      const manager = eslintScope.analyze(tree, {ecmaVersion: 2024, sourceType: goal, range: true, optimistic: true,
        ignoreEval: true, childVisitorKeys: undefined, fallback: 'iteration'});
      const ids = new Map(), variables = [];
      const refs = [];
      for (const scope of manager.scopes) for (const v of scope.variables) {
        ids.set(v, variables.length);
        variables.push([v.name, v.defs.map(d => d.name.range[0]), scope.type, scope.block.range[0], scope.block.range[1]]);
      }
      const add = r => refs.push([r.identifier.range[0], r.resolved ? ids.get(r.resolved) : -1,
                                  (r.isRead() ? 1 : 0) + (r.isWrite() ? 2 : 0), r.init ? 1 : 0]);
      for (const scope of manager.scopes) scope.references.forEach(add);
      out.variables = variables; out.refs = refs;
      out.implicit = [...new Set(manager.globalScope.implicit.variables.map(v => v.name))].sort();
    } catch (e) { out.eslintError = String(e && e.message); }
    return out;
  });
}

// Every jump and every condition depends on a name V8 knows nothing of (`reach_`): no code is unreachable.
function alive({source, goal}) {
  const tree = parse(source, goal), before = [], after = [], stack = [tree];
  while (stack.length) {
    const node = stack.pop();
    if (/^(Return|Throw|Break|Continue)Statement$/.test(node.type)) { before.push([node.start, '{if (reach_) ']); after.push([node.end, '\n}']); }
    const tests = /^(If|While|DoWhile|For)Statement$|^ConditionalExpression$/.test(node.type) ? [node.test] : node.type === 'LogicalExpression' ? [node.left] : [];
    for (const test of tests) {
      if (test) { before.push([test.start, '(reach_, ']); after.push([test.end, ')']); }
      else before.push([source.indexOf(';', skipTo(source, node, node.init ? node.init.end : node.start)) + 1, ' reach_ ']);
    }
    for (const [, c] of children(node)) stack.push(c);
  }
  // at one place: what ends there, then what starts there
  const edits = [...after.map(([at, text]) => [at, 0, text]), ...before.map(([at, text]) => [at, 1, text])].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let out = '', last = 0;
  const shifts = [];
  for (const [at, kind, text] of edits) { out += source.slice(last, at) + text; last = at; shifts.push([at, out.length - at]); }
  out += source.slice(last);
  const moved = new Map();
  const places = [0, source.length, ...identifiers(tree).names.map(([n]) => n.start)];
  (function ends(node) { places.push(node.end); for (const [, c] of children(node)) ends(c); })(tree);
  for (const p of places) {
    let lo = 0, hi = shifts.length;                 // the last edit at or before p
    while (lo < hi) { const mid = (lo + hi) >> 1; if (shifts[mid][0] <= p) lo = mid + 1; else hi = mid; }
    moved.set(p, p + (lo ? shifts[lo - 1][1] : 0));
  }
  return {source: out, moved: [...moved]};
}
// for (;;): the first `;` of the head, behind the comments of an empty initializer
function skipTo(source, node, at) {
  if (node.init) return at - (source[at - 1] === ';' ? 1 : 0);
  at = source.indexOf('(', node.start) + 1;
  for (let m; (m = /^(\s+|\/\*[^]*?\*\/|\/\/.*)/.exec(source.slice(at)));) at += m[0].length;
  return at;
}

// ---- the forms of a file ---------------------------------------------------------------------------------------
// groups: start of an identifier -> new name (without '#').  Names the graph leaves alone are not in it.
function edit(source, edits) {
  edits.sort((a, b) => a[0] - b[0] || a[1] - b[1] || (a[2] === ')') - (b[2] === ')'));
  let out = '', at = 0;
  for (const [s, e, text] of edits) { out += source.slice(at, s) + text; at = e; }
  return out + source.slice(at);
}
function boundNames(node, out) {
  if (!node) return;
  switch (node.type) {
    case 'Identifier': out.push(node); break;
    case 'AssignmentPattern': boundNames(node.left, out); break;
    case 'RestElement': boundNames(node.argument, out); break;
    case 'ArrayPattern': node.elements.forEach(n => boundNames(n, out)); break;
    case 'ObjectPattern': node.properties.forEach(p => boundNames(p.type === 'Property' ? p.value : p, out)); break;
  }
}
function rewrite(source, found, rename, {neutral, extra = [], probe = false, copies = new Map(), writes = new Map(), file = false}) {
  const edits = [];
  let tail = '';
  const evals = new Set(neutral ? found.evals : []);
  for (const [node, how] of found.names) {
    let name = rename.get(node.start);
    if (evals.has(node.start) && name === undefined) name = 'eval_';
    if (probe && writes.has(node.start)) {              // var x = 1 -> var x = u$_12_ = 1
      if (how !== 'bare') edits.push([node.end, node.end, ' = ' + writes.get(node.start)]);
      continue;
    }
    if (name === undefined) continue;
    if (probe && node.type === 'Identifier') name = source.slice(node.start, node.end) + '.' + name;   // x -> x.u$_12_
    let text = name;
    if (how === 'short') text = source.slice(node.start, node.end) + ': ' + name;
    else if (how === 'import') text = source.slice(node.start, node.end) + ' as ' + name;
    else if (how === 'export') text = name + ' as ' + source.slice(node.start, node.end);
    else if (node.type === 'PrivateIdentifier') text = !probe ? '#' + name : how === 'in' ? `'${name}'` : name;
    edits.push([node.start, node.end, text]);
  }
  // `function f() {}` -> `function f() {} f;`: V8 does not compile a function of an inner scope that nothing uses
  for (const [node, bare] of found.functions) {
    if (bare) edits.push([node.start, node.start, '{']);
    const name = rename.get(node.id.start) || source.slice(node.id.start, node.id.end);
    edits.push([node.end, node.end, `${copies.get(node.id.start) || ''} ${probe ? source.slice(node.id.start, node.id.end) : name};${bare ? '}' : ''}`]);
  }
  // the mark of a function (its end; 0: the file), to know in whose code V8 makes an `arguments` object
  // (a script has none, and `-->` must stay at the start of its line)
  // (`#!` stays at the start of the file)
  const top = /^#!/.test(source) ? /^.*(\r\n|[\n\r\u2028\u2029]|$)/.exec(source)[0].length : 0;
  if (probe) for (const [at, end] of [...(file ? [[top, 0]] : []), ...found.bodies]) edits.push([at, at, `;F$_${end}_;`]);
  edits.push(...extra);           // behind the functions' copies: the end of a body can be the end of a function
  // with (o) -> while (eval_, o): not `while (o)`, whose body V8 drops when `o` is a constant
  if (neutral) for (const w of found.withs) {
    const open = source.indexOf('(', w.start) + 1;
    edits.push([w.start, w.start + 4, 'while'], [open, open, 'eval_, ']);
  }
  for (const node of found.exports) {
    const names = [], d = node.declaration;
    if (d.type === 'VariableDeclaration') d.declarations.forEach(x => boundNames(x.id, names));
    else names.push(d.id);
    if (!names.some(n => rename.has(n.start))) continue;
    edits.push([node.start, d.start, '']);
    tail += `;export {${names.map(n => (rename.get(n.start) || n.name) + ' as ' + source.slice(n.start, n.end))}};`;
  }
  return edit(source, edits) + (tail ? '\n' + tail : '');
}

// The bindings one identifier stands for, written out as the ES steps that connect them (so that each has its name):
// links: [[start of the declaration, 'annexb', name of the block's function, name of the `var`, at script level?], …]
//        [[start of the body's declaration, 'param', name of the parameter, name of the `var`], …]
// The block's function must not become a `var` under its new name: a parameter (in a function) or a `let` (at the end
// of a script) of that name prevents it (ES §B.3.2.1, §B.3.2.2); `compare` takes these out again.
function spellOut(source, tree, links) {
  const wanted = new Map(links.map(l => [l[0] + l[1], l])), extra = [], stack = [[tree, null, null, null]];
  const seen = new Set(), parameters = [], copies = new Map();
  let lets = 0;
  while (stack.length) {
    const [node, parent, key, func] = stack.pop();
    let inner = func;
    if (/Function/.test(node.type) && node.body.type === 'BlockStatement') inner = node;
    if (node.type === 'FunctionDeclaration' && node.id) {
      const link = wanted.get(node.id.start + 'annexb');
      if (link) {
        const [, , from, to, script] = link;
        copies.set(node.id.start, `${to} = ${from};`);
        const once = (at, text, what) => { if (!seen.has(at + text)) { seen.add(at + text); extra.push([at, at, what]); return true; } };
        if (script) {
          once(tree.end, to, `\nvar ${to};`);
          if (once(tree.end, from, `\nlet ${from};`)) lets++;
        } else if (!func) {                 // a CommonJS file: the function is Node's
          once(tree.end, to, `\nvar ${to};`);
          if (!parameters.includes(from)) parameters.push(from);
        } else {
          once(func.body.end - 1, to, `\nvar ${to};`);
          const last = func.params[func.params.length - 1];
          const bare = last && /^Arrow/.test(func.type) && !source.slice(func.start, last.start).includes('(');   // x => {}
          if (bare && once(last.start, '(', '(')) once(last.end, ')', ')');
          if (last) once(last.end, from, ', ' + from); else once(func.body.start, from, '@' + from);
        }
      }
    }
    if (node.type === 'Identifier' && wanted.has(node.start + 'param') && func && node.start > func.body.start) {
      const [, , from, to] = wanted.get(node.start + 'param');
      extra.push([func.body.start + 1, func.body.start + 1, `${to} = ${from};`]);
      wanted.delete(node.start + 'param');
    }
    for (const [k, c] of children(node).reverse()) stack.push([c, node, k, inner]);     // in source order
  }
  return {extra, lets, parameters, copies};
}
// A function without parameters: its new ones go before the `)` (or before the `)` of an arrow's empty list).
function placeParameters(source, extra) {
  const at = new Map();
  const out = [];
  for (const e of extra) {
    if (e[2][0] !== '@') { out.push(e); continue; }
    if (!at.has(e[0])) at.set(e[0], []);
    at.get(e[0]).push(e[2].slice(1));
  }
  for (const [body, names] of at) {
    const close = source.lastIndexOf(')', body);
    out.push([close, close, names.join(', ')]);
  }
  return out;
}

// ---- V8 --------------------------------------------------------------------------------------------------------
const WRAPPER = ['exports', 'require', 'module', '__filename', '__dirname'];   // of a CommonJS file (Node)
const FLAGS = ['--no-warnings', '--experimental-vm-modules', '--stack-size=30000', '--no-lazy', '--no-flush-bytecode',
  '--no-compilation-cache', '--no-enable-lazy-source-positions', '--no-ignition-elide-noneffectful-bytecodes',
  '--no-ignition-elide-redundant-tdz-checks', '--no-ignition-reo'];

function compileAll(file) {       // the child: prints a marker and the bytecode of every form
  const vm = require('node:vm'), v8 = require('node:v8');
  const forms = JSON.parse(fs.readFileSync(file, 'utf8'));
  v8.setFlagsFromString('--print-bytecode');
  const errors = {};
  for (const [id, goal, source, wrapper] of forms) {
    new vm.Script(`"@@FORM ${id}@@"`);
    try {
      if (goal === 'module') new vm.SourceTextModule(source, {identifier: 'm.mjs'});
      else if (goal === 'commonjs') vm.compileFunction(source, wrapper);
      else new vm.Script(source, {filename: 's.js'});
    } catch (e) { errors[id] = String(e && e.name + ': ' + e.message); }
  }
  new vm.Script('"@@FORM end@@"');
  fs.writeFileSync(file + '.errors', JSON.stringify(errors));
}

// opcode -> the operand that is an index into the constant pool
const CONSTANT = {LdaConstant: 0, LdaGlobal: 0, LdaGlobalInsideTypeof: 0, StaGlobal: 0, StaLookupSlot: 0, GetNamedProperty: 1,
  GetNamedPropertyFromSuper: 1, SetNamedProperty: 1, DefineNamedOwnProperty: 1, CreateClosure: 0, CreateBlockContext: 0,
  CreateCatchContext: 1, CreateWithContext: 1, CreateFunctionContext: 0, CreateEvalContext: 0, CreateRegExpLiteral: 0,
  CreateArrayLiteral: 0, CreateObjectLiteral: 0, GetTemplateObject: 0, ThrowReferenceErrorIfHole: 0};
const TABLE = {SwitchOnSmiNoFeedback: 0, SwitchOnGeneratorState: 1};
// V8 prints the low byte of every unit of a two-byte string (`u#…`): such a name is known by its mark only
const RENAMED = /\$_(\d+)_/g;
const plain = text => text.replace(RENAMED, '');

function parseFunction(lines) {
  const code = [], pool = new Map(), at = new Map(), handlers = [];
  // `name (0x… <SharedFunctionInfo name>)]`: the first one can be a guess for debugging, the second is the name
  let head = lines[0].slice(lines[0].indexOf(' (0x')).replace(/0x[0-9a-f]+ /g, ''), counts = [], inPool = false, inHandlers = false, last = null;
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i];
    let m;
    if (!inPool && (m = /^ *(?:\d+ [SE]> +)?0x[0-9a-f]+ @ +(\d+) : (?:[0-9a-f]{2} )+ *(.*)$/.exec(line))) {
      at.set(+m[1], code.length); code.push(m[2]);
    } else if (/^(Parameter|Register) count|^Frame size/.test(line)) counts.push(line);
    else if (/^Constant pool/.test(line)) inPool = true;
    else if (/^Handler Table/.test(line)) { inPool = false; inHandlers = true; }
    else if (/^Source Position Table/.test(line)) break;
    else if (inPool && (m = /^ +(\d+)(?:-(\d+))?: (0x[^]*|-?\d+)$/.exec(line))) {
      last = m[3];
      for (let k = +m[1]; k <= +(m[2] || m[1]); k++) pool.set(k, m[3]);
    } else if (inPool && !/^ - |^0x/.test(line) && last !== null) {
      for (const [k, v] of pool) if (v === last) pool.set(k, v + '\n' + line);
      last += '\n' + line;
    } else if (inHandlers && (m = /^ +\( *(\d+), *(\d+)\) +-> +(\d+) (.*)$/.exec(line))) handlers.push([+m[1], +m[2], +m[3], m[4]]);
  }
  const text = k => (pool.get(k) || '?').replace(/0x[0-9a-f]+ /g, '').replace(/<(\w*)String\[\d+\]/, '<$1String');
  const string = k => {
    const m = /^<\w*String: (u?#|u?")?([^]*)>$/.exec(text(k));
    if (!m) return null;
    return m[2];
  };
  const where = o => at.has(o) ? '@' + at.get(o) : '@end';
  const ops = [];
  for (const raw of code) {
    let line = raw.replace(/\(0x[0-9a-f]+ @ (\d+)\)/g, (_, o) => where(+o)).replace(/@(\d+)(?=[,\s}])/g, (_, o) => /\{/.test(raw) ? where(+o) : '@' + o);
    const space = line.indexOf(' ');
    let op = (space < 0 ? line : line.slice(0, space)).replace(/\.(Extra)?Wide$/, '');
    let args = space < 0 ? '' : line.slice(space + 1);
    let name = null;
    if (/^Jump/.test(op)) { op = op.replace(/Constant$/, ''); args = args.replace(/^\[-?\d+\]/, ''); }
    else {
      const index = op in CONSTANT ? CONSTANT[op] : /^LdaLookup/.test(op) ? 0 : -1;
      if (index >= 0) {
        const parts = args.split(', ');
        const k = +parts[index].slice(1, -1);
        parts[index] = text(k); name = string(k);
        args = parts.join(', ');
      } else if (op in TABLE) { const parts = args.split(', '); parts[TABLE[op]] = ''; args = parts.join(', '); }
    }
    ops.push([op, args, name]);
  }
  return {head, counts, ops, handlers: handlers.map(([a, b, c, d]) => `${where(a)} ${where(b)} ${where(c)} ${d}`)};
}

function forms(file, wanted) {    // the printed output, form by form (read in pieces: it can be large)
  const text = fs.readFileSync(file, 'latin1');
  const blocks = text.split(/^\[generated bytecode for function: /m);
  let current = null;
  const out = new Map();
  for (const block of blocks) {
    const m = /<String\[\d+\]: #@@FORM (.*?)@@>/.exec(block);
    if (m) { current = m[1]; if (current !== 'end') out.set(current, []); continue; }
    if (current !== null && current !== 'end') out.get(current).push(block);
  }
  return out;
}
const NAMED = /^(LdaGlobal|LdaGlobalInsideTypeof|StaGlobal)$/;

function summary(blocks, renumber) {
  const text = [], globals = {}, lookups = {}, holes = {}, marks = new Set(), makers = [];
  const bump = (t, n) => { t[n] = (t[n] || 0) + 1; };
  const cells = new Map();
  for (const block of blocks) {
    const f = parseFunction(block.split('\n'));
    text.push('FUNCTION ' + plain(f.head), ...f.counts);
    const own = f.ops.find(o => o[0] === 'LdaGlobal' && /^F\$_\d+_$/.test(o[2] || ''));
    if (own && f.ops.some(o => /^Create(Unm|M)appedArguments$/.test(o[0]))) makers.push(+own[2].slice(3, -1));
    f.ops.forEach(([op, args, name], i) => {
      if (NAMED.test(op)) bump(globals, name === null ? '?' : name);     // null: a name V8 prints with a line break
      else if (/^(LdaLookup|StaLookup)/.test(op)) bump(lookups, name);
      else if (op === 'ThrowReferenceErrorIfHole') bump(holes, name);
      else if (op === 'LdaConstant' && /\$_\d+_$/.test(name || '') && f.ops.slice(i + 1, i + 5).some(o => o[0] === 'CallRuntime' || o[0] === 'CallRuntimeForPair'
               ? /LoadLookupSlotForCall|DeleteLookupSlot/.test(o[1]) : false)) bump(lookups, name);
      if (renumber && /ModuleVariable$/.test(op)) args = args.replace(/^\[(-?)\d+\]/, (c, s) => {
        if (!cells.has(c)) cells.set(c, `[${s}cell${cells.size}]`);
        return cells.get(c);
      });
      if (name !== null && /^[uw]\$_\d+_$/.test(name)) marks.add(name);   // the mark of a use (probe)
      text.push(op + ' ' + plain(args));
    });
    text.push(...f.handlers);
  }
  return {text, globals, lookups, holes, marks, makers};
}

function bytecode(cases) {
  const list = [], info = [];
  cases.forEach((c, i) => {
    const tree = parse(c.source, c.goal);
    const found = identifiers(tree);
    const rename = new Map(c.rename);
    const neutral = found.evals.length + found.withs.length > 0;
    const push = (kind, source, wrapper = WRAPPER) => list.push([`${i}:${kind}`, c.goal, source, wrapper]);
    push('original', rewrite(c.source, found, new Map(), {neutral: true}));
    push('renamed', rewrite(c.source, found, rename, {neutral: true}), c.wrapper);
    push('probe', rewrite(c.source, found, new Map(c.probe), {neutral: true, probe: true, writes: new Map(c.writes), file: c.goal === 'commonjs'}));
    if (neutral) push('dynamic', rewrite(c.source, found, new Map(c.dynamic), {neutral: false}), c.wrapper);
    const lets = {};
    for (const [kind, r, links, wrapper] of c.forms || []) {
      const spelled = spellOut(c.source, tree, links);
      lets[kind] = spelled.lets;
      push(kind, rewrite(c.source, found, new Map(r), {neutral: true, extra: placeParameters(c.source, spelled.extra), copies: spelled.copies}),
           (wrapper || WRAPPER).concat(spelled.parameters));
    }
    info.push({neutral, lets});
  });
  const formFile = output + '.forms', printed = output + '.printed';
  fs.writeFileSync(formFile, JSON.stringify(list));
  const fd = fs.openSync(printed, 'w');
  const child = spawnSync(process.execPath, [...FLAGS, __filename, 'compile', formFile], {stdio: ['ignore', fd, 'inherit']});
  fs.closeSync(fd);
  if (child.status !== 0) throw new Error(`the compiling child ended with ${child.status} ${child.signal}`);
  const errors = JSON.parse(fs.readFileSync(formFile + '.errors', 'utf8'));
  const all = forms(printed);
  for (const f of [formFile, formFile + '.errors', printed]) if (!process.env.KEEP) fs.unlinkSync(f);
  const compare = (a, b) => {
    if (a.length === b.length && a.every((l, i) => l === b[i])) return null;
    let i = 0;
    while (i < a.length && a[i] === b[i]) i++;
    let f = i;
    while (f > 0 && !/^FUNCTION/.test((a[f] || ''))) f--;
    return [a[f] || '', a.slice(Math.max(f, i - 1), i + 3).join(' | '), b.slice(Math.max(f, i - 1), i + 3).join(' | ')];
  };
  return cases.map((c, i) => {
    const out = {errors: {}};
    const get = kind => {
      const id = `${i}:${kind}`;
      if (errors[id]) { out.errors[kind] = errors[id]; return null; }
      return all.get(id) || [];
    };
    const first = get('original');
    if (first === null) return out;
    const original = summary(first);
    out.instructions = original.text.length;
    out.functions = first.map(b => { const m = /<SharedFunctionInfo ?(.*?)>\)\]/.exec(b.slice(0, 400)); return m ? m[1] : null; });
    // a form with more declarations: the sizes of the lists, the number of parameters, and `lets` at a script's end
    const sizes = (lines, lets) => {
      const out = lines.map(l => l.replace(/<FixedArray\[\d+\]>/, '<FixedArray>').replace(/^Parameter count.*/, '')
        .replace(/^LdaImmutable/, 'Lda'));      // V8 does not count its own copy (§B.3.2) as an assignment
      let end = out.findIndex((l, i) => i > 0 && l.startsWith('FUNCTION'));
      if (end < 0) end = out.length;
      for (let i = end - 1; i > 0 && lets > 0; i--)
        if (/^StaCurrentScriptContextSlot/.test(out[i]) && /^LdaUndefined/.test(out[i - 1])) { out.splice(i - 1, 2); i--; lets--; }
      return out;
    };
    const against = (kind, loose) => {
      const blocks = get(kind);
      if (blocks === null) return {diff: ['', 'does not compile', out.errors[kind]]};
      const s = summary(blocks);
      // loose: a `var` that is written out is one more entry in the list of the script's globals
      let diff = loose ? compare(sizes(original.text, 0), sizes(s.text, info[i].lets[kind])) : compare(original.text, s.text), renumbered = false;
      if (diff && c.goal === 'module') {
        const again = compare(summary(first, true).text, summary(blocks, true).text);
        if (!again) { diff = null; renumbered = true; }
      }
      return {diff, renumbered, globals: s.globals, holes: s.holes};
    };
    out.unmarked = identifiers(parse(c.source, c.goal)).names.filter(([, how]) => how === 'bare').map(([n]) => n.start);
    out.renamed = against('renamed');
    out.forms = {};
    for (const [kind] of c.forms || []) out.forms[kind] = against(kind, true);
    const probe = get('probe');
    const count = op => original.text.filter(l => l.startsWith(op)).length;
    out.arguments = [count('CreateMappedArguments'), count('CreateUnmappedArguments')];
    if (probe) { const s = summary(probe); out.live = [...s.marks]; out.makers = s.makers; }
    if (info[i].neutral) { const d = get('dynamic'); if (d) { const s = summary(d); out.lookups = s.lookups; } }
    return out;
  });
}

if (mode === 'compile') compileAll(input);
else {
  const cases = JSON.parse(fs.readFileSync(input, 'utf8'));
  fs.writeFileSync(output, JSON.stringify(mode === 'scan' ? scan(cases) : mode === 'alive' ? cases.map(alive) : bytecode(cases)));
}
