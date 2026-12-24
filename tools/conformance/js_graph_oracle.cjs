// What check_js_graph.py and check_js_lists.py expect of a JavaScript file (javascript-property-graph-spec.md §15.5.1).
//
//   node js_graph_oracle.cjs IN.json OUT.json      IN: [{source, goal}]   goal: script / module / commonjs / auto
//
// Read from the tree of acorn 8.14.1, with eslint-scope 9.1.2 for the question whose `require` / `exports` a name is
// and typescript 5.9.3 for the JSDoc comments.  Nothing of Orion is used.  For every file:
//   rows   every construct that has a node of its own: [kind, start, end, attributes, parent (index of a row), role]
//   binds  every identifier that declares: [start, kind, init, hoisted, more (param_index, imported, module, member …)]
//   docs   {start of a function or class: the first line of its JSDoc comment}, for files that have one
//   lists  what `orion-parser list` has to say: functions, classes, globals, imports, exports, calls
'use strict';
const fs = require('node:fs');
const {Worker, isMainThread} = require('node:worker_threads');
if (isMainThread) {
  const worker = new Worker(__filename, {argv: process.argv.slice(2), resourceLimits: {stackSizeMb: 900, maxOldGenerationSizeMb: 4096}});
  worker.on('error', e => { console.error(e); process.exit(1); });
  worker.on('exit', code => { process.exitCode = code; });
  return;
}
const {isBuiltin} = require('node:module');
const acorn = require('acorn'), eslintScope = require('eslint-scope'), ts = require('typescript');
if (acorn.version !== '8.14.1' || eslintScope.version !== '9.1.2' || ts.version !== '5.9.3') throw new Error('reference versions');

const NodeParser = acorn.Parser.extend(Base => class extends Base { get allowNewDotTarget() { return true; } });
function read(source, goal) {
  const base = {ecmaVersion: 2024, ranges: true, allowHashBang: true};
  if (goal === 'commonjs') {
    const tree = NodeParser.parse(source, {...base, sourceType: 'script', allowReturnOutsideFunction: true});
    // the body of Node's function: its let / const / class cannot have the names of the parameters
    for (const s of tree.body) for (const id of s.type === 'ClassDeclaration' ? [s.id] : s.type === 'VariableDeclaration' && s.kind !== 'var' ? s.declarations.flatMap(d => boundNames(d.id)) : [])
      if (['exports', 'require', 'module', '__filename', '__dirname'].includes(id.name)) throw new SyntaxError(`${id.name} is a parameter`);
    return tree;
  }
  return acorn.parse(source, {...base, sourceType: goal});
}

// -- small questions about the tree ------------------------------------------------------------------------------
const isString = n => n != null && n.type === 'Literal' && typeof n.value === 'string' && !n.regex && n.bigint == null;
const isFunction = n => /Function/.test(n.type);
const anonymous = n => (n.type === 'ArrowFunctionExpression' || (n.type === 'FunctionExpression' || n.type === 'ClassExpression') && !n.id);
function propertyKey(owner, key = owner.key) {
  if (owner.computed) return '[computed]';
  if (key.type === 'PrivateIdentifier') return '#' + key.name;
  return key.type === 'Identifier' ? key.name : key.bigint != null ? key.bigint : String(key.value);
}
const moduleName = n => n.type === 'Identifier' ? n.name : n.value;
function hasExpression(p) {     // ContainsExpression, ES 15.1.2
  if (!p) return false;
  switch (p.type) {
    case 'AssignmentPattern': return true;
    case 'RestElement': return hasExpression(p.argument);
    case 'ArrayPattern': return p.elements.some(hasExpression);
    case 'ObjectPattern': return p.properties.some(q => q.type === 'RestElement' ? hasExpression(q) : q.computed || hasExpression(q.value));
  }
  return false;
}
function boundNames(p, out = []) {
  if (!p) return out;
  switch (p.type) {
    case 'Identifier': out.push(p); break;
    case 'AssignmentPattern': boundNames(p.left, out); break;
    case 'RestElement': boundNames(p.argument, out); break;
    case 'ArrayPattern': p.elements.forEach(e => boundNames(e, out)); break;
    case 'ObjectPattern': p.properties.forEach(q => boundNames(q.type === 'RestElement' ? q : q.value, out));
  }
  return out;
}
function written(node) {        // a name, or a path of properties from one
  switch (node.type) {
    case 'Identifier': return node.name;
    case 'ThisExpression': return 'this';
    case 'Super': return 'super';
    case 'MetaProperty': return node.meta.name + '.' + node.property.name;
    case 'ChainExpression': return written(node.expression);
    case 'MemberExpression': {
      if (node.computed) return null;
      const base = written(node.object);
      return base === null ? null : base + (node.optional ? '?.' : '.') + (node.property.type === 'PrivateIdentifier' ? '#' : '') + node.property.name;
    }
  }
  return null;
}
// (x) = …: a target in parentheses names nothing (ES 8.4.5).  acorn's onToken tells.
function targetName(target, tokens) {
  if (target.type !== 'Identifier') return null;
  const at = tokens.byStart.get(target.start);
  const before = tokens.list[at - 1], after = tokens.list[at + 1];
  return before && after && before.type.label === '(' && after.type.label === ')' ? null : target.name;
}
function number(value) {
  return Number.isFinite(value) ? value : {$number: String(value)};
}

// -- the tree ------------------------------------------------------------------------------------------------------
class Reader {
  constructor(source, goal) {
    this.source = source;
    this.tokens = {list: [], byStart: new Map()};
    this.rows = [];
    this.lists = {functions: [], classes: [], globals: [], imports: [], exports: [], calls: []};
    this.goal = goal;
    if (goal === 'auto') {
      try { this.tree = read(source, 'script'); this.goal = 'script'; } catch { this.tree = read(source, 'module'); this.goal = 'module'; }
    } else this.tree = read(source, goal);
    for (const token of this.tokensOf()) { this.tokens.byStart.set(token.start, this.tokens.list.length); this.tokens.list.push(token); }
  }
  tokensOf() {
    const out = [];
    const options = {ecmaVersion: 2024, allowHashBang: true, sourceType: this.goal === 'module' ? 'module' : 'script',
                     allowReturnOutsideFunction: this.goal === 'commonjs', onToken: out};
    NodeParser.parse(this.source, options);
    return out;
  }
  // `at`: {parent, role, maybe (can be skipped), stmt, how (what happens to a pattern's names)}
  row(kind, node, attrs, at, start = node.start, end = node.end) {
    if (kind === 'Block') attrs.depth = this.depth(at.parent) + 1;
    if (at.stmt) attrs.stmt = [at.stmt.start, at.stmt.end];
    this.rows.push([kind, start, end, attrs, at.parent, at.role]);
    return this.rows.length - 1;
  }
  // Blocks around a row in the same function (or the file)
  depth(row) {
    let n = 0;
    for (; row !== null && this.rows[row][0] !== 'Func' && this.rows[row][0] !== 'File'; row = this.rows[row][4]) n += this.rows[row][0] === 'Block';
    return n;
  }
  // this, super, new.target: they belong to the first function that is no arrow (ES 9.4.3)
  receiver(isThis) {
    let code = this.code;
    for (; code.arrow; code = code.outer) if (isThis) code.attrs.uses_this = true;
    if (isThis) code.attrs.uses_this = true;
    return code.row;
  }
  // `arguments`, when nothing in the file declares the name: the object of the first function that has one
  argumentsUsed() {
    let code = this.code;
    while (code.arrow) code = code.outer;
    if (code.row !== 0 || this.goal === 'commonjs') code.attrs.uses_arguments = true;
  }
  inside(row, attrs, strict, arrow, run) {
    const outer = this.code;
    this.code = {row, attrs, strict, arrow, outer};
    run();
    this.code = outer;
  }
  bind(id, kind, init, hoisted, more = {}) { this.binds.push([id.start, kind, init, hoisted, more]); }
  bindAll(pattern, kind, init, hoisted, more) { for (const id of boundNames(pattern)) this.bind(id, kind, init, hoisted, more); }
  read() {
    const tree = this.tree;
    // code: the function whose code it is ({row, its attributes, strict, arrow, outer})
    const strict = this.goal === 'module' || strictBody(tree.body);
    const file = {goal: this.goal, strict, uses_this: false, has_direct_eval: false, uses_arguments: false};
    this.rows.push(['File', 0, this.source.length, file, null, null]);
    this.code = {row: 0, attrs: file, strict, arrow: false, outer: null};
    this.binds = [];
    this.scope = {name: '<module>', path: '', func: null};
    if (this.goal === 'commonjs') this.node = new CommonJS(this);
    for (const statement of tree.body) this.visit(statement, {parent: 0, role: 'body'});
    this.globals();
    return this;
  }
  all(nodes, at) { for (const n of nodes) if (n) this.visit(n, at); }

  func(node, at, kind, name, options = {}) {
    const span = options.span || node;
    const strict = this.code.strict || node.body.type === 'BlockStatement' && strictBody(node.body.body);
    const attrs = {func_kind: kind, name: name ?? '', is_async: !!node.async, is_generator: !!node.generator,
                   is_static: !!options.isStatic, computed: !!options.computed, strict,
                   is_private: !!options.isPrivate, simple_params: node.params.every(p => p.type === 'Identifier'),
                   uses_this: false, uses_arguments: false, has_direct_eval: false};
    const self = this.row('Func', span, attrs, at);
    node.params.forEach((p, i) => {
      const more = {param_index: i};
      if (p.type === 'RestElement') more.rest = true;
      if (p.type === 'AssignmentPattern' && p.left.type === 'Identifier') more.default = this.source.slice(p.right.start, p.right.end);
      this.bindAll(p, 'param', true, false, more);
    });
    if (kind === 'declaration') this.bind(node.id || node, node.id ? 'function' : 'default-export', true, true);
    if (kind === 'expression' && node.id) this.bind(node.id, 'fn-name', true, true);
    const outer = this.scope;
    const own = (options.isStatic ? 'static ' : '') + (kind === 'getter' ? 'get ' : kind === 'setter' ? 'set ' : '')
      + (name ?? (kind === 'arrow' ? '<arrow>' : '<anonymous>'));
    this.scope = {name: outer.path + own, path: outer.path + own + '.<locals>.', func: node};
    this.lists.functions.push({name: name ?? '', func_kind: kind, start: span.start, scope: outer.name, async: !!node.async,
      generator: !!node.generator, static: !!options.isStatic, params: (node.params || []).map(p => p.type === 'Identifier' ? p.name : this.source.slice(p.start, p.end)),
      qualname: this.scope.name});
    this.inside(self, attrs, strict, kind === 'arrow', () => {
      for (const p of node.params) if (p.type !== 'Identifier') this.visit(p, {parent: self, role: 'param', how: 'declare'});
      let body = {parent: self, role: 'body'};
      const separate = node.params.some(hasExpression);
      if (node.body.type === 'BlockStatement') {
        body.parent = this.row('Block', node.body, separate ? {scope_kind: 'function-body'} : {}, body);
        this.all(node.body.body, body);
      } else {
        if (separate) body.parent = this.row('Block', node.body, {scope_kind: 'function-body'}, body);
        this.visit(node.body, {...body, role: 'value'});
      }
    });
    this.scope = outer;
    return self;
  }
  // the function a field's initializer / a static block is (ES 15.7.10, 15.7.11)
  initializer(span, at, kind, name, isStatic, label, inside) {
    const attrs = {func_kind: kind, name, is_async: false, is_generator: false, is_static: isStatic, computed: false, strict: true,
      is_private: false, simple_params: true, uses_this: false, uses_arguments: false, has_direct_eval: false};
    const self = this.row('Func', span, attrs, at);
    const outer = this.scope;
    this.scope = {name: outer.path + label, path: outer.path + label + '.<locals>.', func: span};
    this.inside(self, attrs, true, false, () => inside(self));
    this.scope = outer;
  }
  klass(node, at, name) {
    const self = this.row('Type', node, {name: name ?? '', category: 'class'}, at);
    const outer = this.scope;
    const members = node.body.body;
    this.lists.classes.push({name: name ?? '', start: node.start, scope: outer.name, qualname: outer.path + (name ?? '<class>'),
      bases: node.superClass ? [this.source.slice(node.superClass.start, node.superClass.end)] : [],
      methods: members.filter(m => m.type === 'MethodDefinition').length,
      fields: members.filter(m => m.type === 'PropertyDefinition').map(m => propertyKey(m))});
    this.scope = {name: outer.path + (name ?? '<class>'), path: outer.path + (name ?? '<class>') + '.', func: node, caller: outer.caller ?? outer.name};
    if (node.type === 'ClassDeclaration') this.bind(node.id || node, node.id ? 'class' : 'default-export', true, false);
    if (node.id) this.bind(node.id, 'class-name', true, false);
    const around = this.code;
    this.code = {...around, strict: true};           // (a class is strict code, its keys and `extends` too)
    if (node.superClass) this.visit(node.superClass, {parent: self, role: 'heritage', maybe: at.maybe});
    for (const m of members) {
      if (m.key && m.key.type === 'PrivateIdentifier') {
        const first = members.find(x => x.key && x.key.type === 'PrivateIdentifier' && x.key.name === m.key.name);
        const what = first.type === 'PropertyDefinition' ? 'field' : first.kind === 'method' ? 'method' : 'accessor';
        this.bind(m.key, 'private', m.type === 'PropertyDefinition', false, {member: what, is_static: first.static});
      }
      const here = {parent: self, role: 'member', maybe: at.maybe};
      if (m.type === 'StaticBlock') {
        this.initializer(m, here, 'static-block', '', true, '<static>', func => this.all(m.body, {parent: func, role: 'body'}));
      } else if (m.type === 'MethodDefinition') {
        if (m.computed) this.visit(m.key, {...here, role: 'key'});
        this.func(m.value, here, {get: 'getter', set: 'setter', constructor: 'constructor', method: 'method'}[m.kind],
          propertyKey(m), {span: m, isStatic: m.static, computed: m.computed, isPrivate: m.key.type === 'PrivateIdentifier'});
      } else {
        const name = propertyKey(m);
        const field = this.row('Ope', m, {type: 'Property', name, declared: 'field', computed: m.computed, shorthand: false, is_static: m.static}, here);
        if (m.computed) this.visit(m.key, {parent: field, role: 'key', maybe: at.maybe});
        if (m.value) {
          this.initializer(m.value, {parent: field, role: 'value'}, 'field-init', name, m.static, `${m.static ? 'static ' : ''}<field ${name}>`,
            func => this.visit(m.value, {parent: func, role: 'value', name: anonymous(m.value) ? name : undefined}));
        }
      }
    }
    this.scope = outer;
    this.code = around;
    return self;
  }
  call(node, at, kind, callee, optional = false) {
    const text = callee === null ? '<expr>' : callee;
    const maybe = !!(at.maybe || node.$skippable);
    const caller = this.scope;
    this.lists.calls.push({callee: text, call_kind: kind, optional, conditional: maybe, start: node.start, end: node.end, caller: caller.caller ?? caller.name});
    return this.row('Call', node, {callee: text, callee_name: callee ?? '', call_kind: kind, optional, conditional: maybe}, at);
  }
  taken(node, form, module, taker, at) {        // require("m") / import("m"), and what the declaration around it takes
    let names = [];
    let init = node, whole = taker, member = null;
    const up = node.$parents;
    if (up) {
      let [parent, ...rest] = up;
      let ok = true;
      if (form === 'dynamic') { ok = parent.type === 'AwaitExpression'; init = parent; [parent, ...rest] = rest; }
      if (ok && parent && parent.type === 'MemberExpression' && parent.object === init && !parent.optional) {
        member = parent.computed ? (isString(parent.property) ? parent.property.value : null) : parent.property.type === 'Identifier' ? parent.property.name : null;
        ok = member !== null; init = parent; [parent, ...rest] = rest;
      }
      if (ok && parent && parent.type === 'VariableDeclarator' && parent.init === init) {
        const id = parent.id, local = id.type === 'Identifier' ? id.name : null;
        if (member !== null) names = [[member, local]];
        else if (id.type !== 'ObjectPattern') names = [['*', local]];
        else names = id.properties.map(p => {
          let v = p.type === 'RestElement' ? p.argument : p.value;
          if (v.type === 'AssignmentPattern') v = v.left;
          return [p.type === 'RestElement' ? '*' : propertyKey(p), v.type === 'Identifier' ? v.name : null];
        });
      }
    }
    this.row('Import', node, {form, module, names}, at);
    this.listImport(node, form, module, names);
  }
  listImport(node, form, module, names) {
    for (const [imported, local] of names.length ? names : [[null, null]])
      this.lists.imports.push({name: local, imported, module, statement: form, start: node.start, scope: this.scope.name,
        builtin: module !== null && isBuiltin(module)});
  }
  given(node, form, module, names, at) {
    this.row('Export', node, {form, module, names}, at);
    for (const [local, name] of names) this.lists.exports.push({name, local, module, statement: form, start: node.start});
  }

  visit(node, at) {
    // one level down, evaluated whenever this node is
    const down = (parent, role, more) => ({parent, role, maybe: at.maybe, ...more});
    const ope = (type, name, more) => this.row('Ope', node, {type, name, ...more}, at);
    const name = at.name;
    switch (node.type) {
      // names
      case 'Identifier': {
        if (at.how === 'declare') return;
        const attrs = {name: node.name, access: at.how || 'read'};
        if (at.maybe) attrs.conditional = true;
        if (at.part) attrs.partial = true;
        if (at.type) attrs.typeof = true;
        if (at.exported) attrs.export = true;
        this.row('Use', node, attrs, at);
        if (node.name === 'arguments') this.argumentsUsed();
        return;
      }
      case 'PrivateIdentifier': {
        const attrs = {name: '#' + node.name, access: at.how || 'read', private: true};
        if (at.maybe) attrs.conditional = true;
        this.row('Use', node, attrs, at);
        return;
      }
      case 'ThisExpression': ope('This', undefined, {binds: this.receiver(true)}); return;
      case 'Super': ope('Super', undefined, {binds: this.receiver(false)}); return;
      case 'MetaProperty': ope('Meta', node.meta.name + '.' + node.property.name, {binds: node.meta.name === 'import' ? 0 : this.receiver(false)}); return;
      // constants
      case 'Literal':
        if (node.regex) this.row('Str', node, {raw: node.raw, value: node.raw, regex: {pattern: node.regex.pattern, flags: node.regex.flags}}, at);
        else if (node.bigint != null) this.row('Num', node, {raw: node.raw, value: node.bigint, literal: 'bigint'}, at);
        else if (typeof node.value === 'string') this.row('Str', node, {raw: node.raw, value: node.value}, at);
        else if (typeof node.value === 'number') this.row('Num', node, {raw: node.raw, value: number(node.value), literal: 'number'}, at);
        else this.row('Num', node, {raw: node.raw, value: node.value, literal: node.value === null ? 'null' : 'boolean'}, at);
        return;
      case 'TemplateElement':
        if (node.start !== node.end) this.row('Str', node, {raw: node.value.raw, value: node.value.cooked ?? null, template: true}, at);
        return;
      // operators
      case 'AssignmentExpression': {
        const logical = /^(&&|\|\||\?\?)=$/.test(node.operator), plain = node.operator === '=';
        const self = ope(plain ? 'Assign' : logical ? 'LogicalAssign' : 'AugAssign', node.operator);
        const pattern = /Pattern$/.test(node.left.type);
        this.visit(node.left, down(self, 'lhs', {how: plain ? 'write' : 'readwrite', part: pattern}));
        const inferred = plain || logical ? targetName(node.left, this.tokens) : null;
        this.visit(node.right, down(self, 'rhs', {maybe: at.maybe || logical, name: inferred ?? undefined}));
        if (this.node) this.node.assignment(node, self);
        return;
      }
      case 'UpdateExpression': this.visit(node.argument, down(ope('Update', node.operator, {prefix: node.prefix}), 'operand', {how: 'readwrite'})); return;
      case 'UnaryExpression':
        if (node.operator === 'delete') this.visit(node.argument, down(ope('Delete', 'delete'), 'operand', {how: 'del'}));
        else this.visit(node.argument, down(ope('Unary', node.operator), 'operand', {type: node.operator === 'typeof' && node.argument.type === 'Identifier'}));
        return;
      case 'BinaryExpression': case 'LogicalExpression': {
        const logical = node.type === 'LogicalExpression', self = ope(logical ? 'Logical' : 'Binary', node.operator);
        this.visit(node.left, down(self, 'lhs'));
        this.visit(node.right, down(self, 'rhs', logical ? {maybe: true} : {}));
        return;
      }
      case 'ConditionalExpression': {
        const self = ope('Ternary', '?:');
        this.visit(node.test, down(self, 'cond'));
        this.visit(node.consequent, down(self, 'then', {maybe: true}));
        this.visit(node.alternate, down(self, 'else', {maybe: true}));
        return;
      }
      case 'SequenceExpression': this.all(node.expressions, down(ope('Sequence', ','), 'item')); return;
      case 'SpreadElement': this.visit(node.argument, down(ope('Spread', '...'), 'operand')); return;
      case 'ArrayExpression': this.all(node.elements, down(ope('Array', '[]', holes(node)), 'item')); return;
      case 'TemplateLiteral': this.template(node, down(ope('Template', '`'), 'item'), 'item'); return;
      case 'YieldExpression': case 'AwaitExpression': {
        const attrs = {type: node.type === 'AwaitExpression' ? 'await' : node.delegate ? 'yield*' : 'yield'};
        if (at.maybe) attrs.conditional = true;
        const self = this.row('Jump', node, attrs, at);
        if (node.argument) this.visit(node.argument, down(self, 'value'));
        return;
      }
      case 'ChainExpression': {
        // everything behind a `?.` can be skipped: an element is, when it or one before it in the chain is optional
        const mark = n => {
          if (n.type !== 'MemberExpression' && n.type !== 'CallExpression') return false;
          return n.$skippable = mark(n.type === 'MemberExpression' ? n.object : n.callee) || n.optional;
        };
        mark(node.expression);
        this.visit(node.expression, down(ope('Chain', '?.'), 'operand', {how: at.how}));
        return;
      }
      case 'MemberExpression': {
        const how = at.how || 'read', isPrivate = node.property.type === 'PrivateIdentifier';
        const self = ope('Member', node.computed ? '[]' : (isPrivate ? '#' : '') + node.property.name,
          {access: how, computed: node.computed, optional: !!node.optional, private: isPrivate});
        const changed = how !== 'read' && how !== 'call' && node.object.type === 'Identifier';
        this.visit(node.object, down(self, 'base', {part: changed}));
        const maybe = at.maybe || node.$skippable;
        if (node.computed) this.visit(node.property, down(self, 'index', {maybe}));
        else if (isPrivate) this.visit(node.property, down(self, 'member', {maybe, how}));
        return;
      }
      // calls
      case 'CallExpression': case 'NewExpression': {
        const made = node.type === 'NewExpression';
        const self = this.call(node, at, made ? 'new' : node.callee.type === 'Super' ? 'super' : 'call', written(node.callee), !!node.optional);
        this.visit(node.callee, down(self, 'callee', {how: 'call'}));
        this.all(node.arguments, down(self, 'arg', {maybe: at.maybe || node.$skippable}));
        if (!made && !node.optional && node.callee.type === 'Identifier' && node.callee.name === 'eval') this.code.attrs.has_direct_eval = true;
        if (this.node && !made) this.node.call(node, self);
        return;
      }
      case 'TaggedTemplateExpression': {
        const self = this.call(node, at, 'tagged', written(node.tag));
        this.visit(node.tag, down(self, 'callee', {how: 'call'}));
        this.template(node.quasi, down(self, 'item'), 'arg');
        return;
      }
      case 'ImportExpression': {
        const self = this.call(node, at, 'import', 'import');
        this.visit(node.source, down(self, 'arg'));
        this.taken(node, 'dynamic', isString(node.source) ? node.source.value : null, null, {parent: self, role: 'module'});
        return;
      }
      // objects and patterns
      case 'ObjectExpression': {
        const self = ope('Object', '{}'), outer = this.scope;
        this.scope = {...outer, path: outer.path + (name ?? '<object>') + '.'};
        for (const p of node.properties) {
          const here = down(self, 'item');
          if (p.type === 'SpreadElement') this.visit(p, here);
          else if (p.method || p.kind !== 'init') {
            if (p.computed) this.visit(p.key, down(self, 'key'));
            this.func(p.value, {...here, role: 'member'}, {get: 'getter', set: 'setter', init: 'method'}[p.kind], propertyKey(p), {span: p, computed: p.computed});
          } else this.property(p, here);
        }
        this.scope = outer;
        return;
      }
      case 'ObjectPattern': {
        const self = ope('Pattern', 'object');
        for (const p of node.properties) {
          if (p.type === 'RestElement') this.visit(p, down(self, 'item', {how: at.how, part: at.part}));
          else this.property(p, down(self, 'item', {how: at.how, part: at.part}));
        }
        return;
      }
      case 'ArrayPattern': this.all(node.elements, down(ope('Pattern', 'array', holes(node)), 'item', {how: at.how, part: at.part})); return;
      case 'RestElement': this.visit(node.argument, down(ope('Pattern', 'rest'), 'operand', {how: at.how, part: at.part})); return;
      case 'AssignmentPattern': {
        const self = ope('Pattern', 'default');
        this.visit(node.left, down(self, 'lhs', {how: at.how, part: at.part}));
        this.visit(node.right, down(self, 'rhs', {maybe: true, name: targetName(node.left, this.tokens) ?? undefined}));
        return;
      }
      // functions and classes
      case 'ArrowFunctionExpression': this.func(node, at, 'arrow', name); return;
      case 'FunctionExpression':
        if (node.id) this.func(node, {parent: this.row('Block', node, {scope_kind: 'fn-name'}, at), role: 'value'}, 'expression', node.id.name);
        else this.func(node, at, 'expression', name);
        return;
      case 'FunctionDeclaration':
        if (at.alone) at = {parent: this.row('Block', node, {scope_kind: 'block', implicit: true}, at), role: 'body'};
        this.func(node, at, 'declaration', node.id ? node.id.name : 'default');
        return;
      case 'ClassDeclaration': this.klass(node, at, node.id ? node.id.name : 'default'); return;
      case 'ClassExpression': this.klass(node, at, node.id ? node.id.name : name); return;
      // statements
      case 'ExpressionStatement':
        if (node.directive != null) this.visit(node.expression, down(this.row('Stmt', node, {type: 'directive', name: node.directive}, at), 'value'));
        else this.visit(node.expression, {...at, stmt: node});
        return;
      case 'EmptyStatement': this.row('Stmt', node, {type: 'empty'}, at); return;
      case 'DebuggerStatement': this.row('Stmt', node, {type: 'debugger'}, at); return;
      case 'BreakStatement': case 'ContinueStatement':
        this.row('Jump', node, {type: node.type === 'BreakStatement' ? 'break' : 'continue', label: node.label ? node.label.name : null}, at); return;
      case 'ReturnStatement': case 'ThrowStatement': {
        const self = this.row('Jump', node, {type: node.type === 'ReturnStatement' ? 'return' : 'throw'}, at);
        if (node.argument) this.visit(node.argument, down(self, 'value'));
        return;
      }
      case 'LabeledStatement': this.visit(node.body, down(this.row('Label', node, {name: node.label.name}, at), 'body')); return;
      case 'BlockStatement': this.all(node.body, {parent: this.row('Block', node, {scope_kind: 'block'}, at), role: 'body'}); return;
      case 'IfStatement': {
        const self = this.row('Sel', node, {type: 'if', is_elif: !!at.elif}, at);
        this.visit(node.test, down(self, 'cond'));
        this.visit(node.consequent, down(self, 'then', {alone: true}));
        if (node.alternate) this.visit(node.alternate, down(self, 'else', {alone: true, elif: node.alternate.type === 'IfStatement'}));
        return;
      }
      case 'SwitchStatement': {
        const self = this.row('Sel', node, {type: 'switch'}, at);
        this.visit(node.discriminant, down(self, 'cond'));
        const block = this.row('Block', node, {scope_kind: 'switch'}, {parent: self, role: 'body'}, node.discriminant.end);
        for (const c of node.cases) {
          const one = this.row('Sel', c, {type: c.test ? 'case' : 'default'}, {parent: block, role: 'case'});
          if (c.test) this.visit(c.test, down(one, 'cond'));
          this.all(c.consequent, down(one, 'body'));
        }
        return;
      }
      case 'TryStatement': {
        const self = this.row('Sel', node, {type: 'try'}, at);
        this.visit(node.block, down(self, 'body'));
        if (node.handler) {
          let inner = {parent: this.row('Sel', node.handler, {type: 'catch'}, {parent: self, role: 'handler'}), role: 'body'};
          if (node.handler.param) {
            inner.parent = this.row('Block', node.handler, {scope_kind: 'catch'}, inner);
            this.visit(node.handler.param, {parent: inner.parent, role: 'param', how: 'declare'});
            this.bindAll(node.handler.param, 'catch', true, false);
          }
          this.visit(node.handler.body, inner);
        }
        if (node.finalizer) this.visit(node.finalizer, {parent: this.row('Sel', node.finalizer, {type: 'finally'}, {parent: self, role: 'finally'}), role: 'body'});
        return;
      }
      case 'WhileStatement': case 'DoWhileStatement': {
        const self = this.row('Loop', node, {type: node.type === 'WhileStatement' ? 'while' : 'do'}, at);
        this.visit(node.test, down(self, 'cond'));
        this.visit(node.body, down(self, 'body'));
        return;
      }
      case 'ForStatement': case 'ForInStatement': case 'ForOfStatement': {
        const head = node.type === 'ForStatement' ? node.init : node.left;
        if (head && head.type === 'VariableDeclaration' && head.kind !== 'var') at = {parent: this.row('Block', node, {scope_kind: 'for'}, at), role: 'body'};
        const self = this.row('Loop', node, {type: {ForStatement: 'for', ForInStatement: 'for-in', ForOfStatement: node.await ? 'for-await-of' : 'for-of'}[node.type]}, at);
        const counted = node.type === 'ForStatement';
        if (head && head.type === 'VariableDeclaration') this.declaration(head, {parent: self, role: counted ? 'init' : 'target'}, !counted);
        else if (counted) { if (head) this.visit(head, down(self, 'init')); }
        else this.visit(head, down(self, 'target', {how: 'write', part: /Pattern$/.test(head.type)}));
        if (counted) {
          if (node.test) this.visit(node.test, down(self, 'cond'));
          if (node.update) this.visit(node.update, down(self, 'update'));
        } else this.visit(node.right, down(self, 'iter'));
        this.visit(node.body, down(self, 'body'));
        return;
      }
      case 'WithStatement': {
        const self = this.row('Stmt', node, {type: 'with'}, at);
        this.visit(node.object, down(self, 'object'));
        this.visit(node.body, {parent: this.row('Block', node.body, {scope_kind: 'with'}, {parent: self, role: 'body'}), role: 'body'});
        return;
      }
      case 'VariableDeclaration': this.declaration(node, {...at, stmt: node}); return;
      // modules
      case 'ImportDeclaration': {
        const names = node.specifiers.map(s => [s.type === 'ImportSpecifier' ? moduleName(s.imported)
          : s.type === 'ImportDefaultSpecifier' ? 'default' : '*', s.local.name]);
        this.row('Import', node, {form: 'static', module: node.source.value, names}, at);
        node.specifiers.forEach((s, i) => this.bind(s.local, 'import', true, true, {imported: names[i][0], module: node.source.value}));
        this.listImport(node, 'static', node.source.value, names);
        return;
      }
      case 'ExportNamedDeclaration': {
        const d = node.declaration;
        const names = d ? (d.type === 'VariableDeclaration' ? d.declarations.flatMap(x => boundNames(x.id)) : [d.id]).map(i => [i.name, i.name])
          : node.specifiers.map(s => [moduleName(s.local), moduleName(s.exported)]);
        const self = this.rows.length;
        this.given(node, 'named', node.source ? node.source.value : null, names, at);
        if (d) this.visit(d, {parent: self, role: 'decl'});
        else if (!node.source) for (const s of node.specifiers) this.visit(s.local, {parent: self, role: 'item', exported: true});
        return;
      }
      case 'ExportDefaultDeclaration': {
        const d = node.declaration, plain = /Declaration$/.test(d.type), self = this.rows.length;
        this.given(node, 'default', null, [[plain && d.id ? d.id.name : '*default*', 'default']], at);
        if (!plain) this.bind(node, 'default-export', true, false);
        this.visit(d, {parent: self, role: plain ? 'decl' : 'value', name: !plain && anonymous(d) ? 'default' : undefined});
        return;
      }
      case 'ExportAllDeclaration':
        this.given(node, 'all', node.source.value, [['*', node.exported ? moduleName(node.exported) : '*']], at); return;
    }
    throw new Error('no rule for ' + node.type);
  }
  template(node, at, valueRole) {
    node.quasis.forEach((q, i) => {
      this.visit(q, at);
      if (i < node.expressions.length) this.visit(node.expressions[i], {...at, role: valueRole});
    });
  }
  property(p, at) {
    const name = propertyKey(p);
    const self = this.row('Ope', p, {type: 'Property', name, computed: p.computed, shorthand: p.shorthand}, {parent: at.parent, role: at.role});
    if (p.computed) this.visit(p.key, {parent: self, role: 'key', maybe: at.maybe});
    const inferred = !at.how && !p.shorthand && !(name === '__proto__' && !p.computed) ? name : undefined;
    this.visit(p.value, {parent: self, role: 'value', maybe: at.maybe, how: at.how, part: at.part, name: inferred});
  }
  declaration(node, at, head = false) {
    for (const d of node.declarations) {
      this.bindAll(d.id, node.kind, !!d.init || head, false);
      const self = this.row('Ope', d, d.init ? {type: 'Assign', name: '=', declared: node.kind} : {type: 'Declare', name: node.kind, declared: node.kind}, at);
      this.visit(d.id, {parent: self, role: 'lhs', how: 'declare'});
      if (d.init) this.visit(d.init, {parent: self, role: 'rhs', name: targetName(d.id, this.tokens) ?? undefined});
    }
  }
  // the variables of the file: its own let / const, and every var no function hides (ES 8.2.6 VarScopedDeclarations)
  globals() {
    const found = new Map(), functions = new Set();
    const add = (id, kind) => { if (!found.has(id.name)) found.set(id.name, {name: id.name, decl_kind: kind, start: id.start}); };
    for (let s of this.tree.body) {
      if (s.type === 'ExportNamedDeclaration' && s.declaration || s.type === 'ExportDefaultDeclaration') s = s.declaration;
      while (s.type === 'LabeledStatement') s = s.body;
      if (s.type === 'FunctionDeclaration' && s.id) functions.add(s.id.name);
      if (s.type === 'VariableDeclaration' && s.kind !== 'var') for (const d of s.declarations) for (const id of boundNames(d.id)) add(id, s.kind);
    }
    const stack = [...this.tree.body].reverse();
    while (stack.length) {
      const n = stack.pop();
      if (isFunction(n) || /^Class/.test(n.type)) continue;
      if (n.type === 'VariableDeclaration' && n.kind === 'var') for (const d of n.declarations) for (const id of boundNames(d.id)) add(id, 'var');
      const inner = [];
      for (const key of ['declaration', 'body', 'block', 'handler', 'finalizer', 'consequent', 'alternate', 'cases', 'init', 'left']) {
        const v = n[key];
        for (const c of Array.isArray(v) ? v : [v]) if (c && typeof c === 'object' && /Statement$|Declaration$|^SwitchCase$|^CatchClause$/.test(c.type)) inner.push(c);
      }
      stack.push(...inner.sort((x, y) => y.start - x.start));
    }
    this.lists.globals = [...found.values()].filter(v => !functions.has(v.name));
  }
}
const strictBody = statements => {
  for (const s of statements) { if (s.directive == null) return false; if (s.directive === 'use strict') return true; }
  return false;
};
const holes = n => n.elements.includes(null) ? {holes: n.elements.flatMap((e, i) => e ? [] : [i])} : {};

// -- CommonJS: is it Node's require / module / exports, and does nothing in the file replace it? ------------------------
class CommonJS {
  constructor(reader) {
    this.reader = reader;
    const tree = reader.tree;
    // parents, and for every name the scope it is in
    const parents = new Map();
    (function walk(node, up) {
      if (node.type === 'CallExpression' || node.type === 'ImportExpression') node.$parents = up.slice(0, 4);
      for (const key of Object.keys(node)) {
        if (key === '$parents') continue;
        const v = node[key];
        for (const c of Array.isArray(v) ? v : [v]) if (c && typeof c === 'object' && typeof c.type === 'string') { parents.set(c, node); walk(c, [node, ...up.slice(0, 3)]); }
      }
    })(tree, []);
    this.parents = parents;
    const manager = eslintScope.analyze(tree, {ecmaVersion: 2024, sourceType: 'script', optimistic: true, ignoreEval: true,
      childVisitorKeys: undefined, fallback: node => Object.keys(node).filter(k => !k.startsWith('$'))});
    this.wrapper = new Map();       // identifier -> is it (still) the parameter of Node's wrapper?
    const top = manager.globalScope;
    const references = [];
    for (const scope of manager.scopes) for (const r of scope.references) references.push(r);
    this.replaced = new Set();
    // (eslint-scope puts the function of `if (a) function f() {}` outside; it is in a block of its own, ES B.3.3)
    const alone = d => parents.get(d.node).type === 'IfStatement';
    for (const v of top.variables) if (v.defs.some(d => d.type === 'FunctionName' && !alone(d))) this.replaced.add(v.name);
    for (const r of references) {
      const name = r.identifier.name;
      if (!['require', 'module', 'exports', 'Object'].includes(name)) continue;
      const mine = r.resolved === null || r.resolved.scope === top;
      this.wrapper.set(r.identifier, mine && !this.hidden(r.identifier));
      if (r.identifier.name === 'Object' && r.resolved !== null) this.wrapper.set(r.identifier, false);
      if (mine && r.isWrite() && !(name === 'exports' && this.staysTheSame(r.identifier))) this.replaced.add(name);
    }
  }
  // `with` around the name, or a sloppy eval in a function around it, can put another binding in between
  hidden(id) {
    for (let node = id, up = this.parents.get(id); up; node = up, up = this.parents.get(up)) {
      if (up.type === 'WithStatement' && up.body === node) return true;
      if (up.type === 'IfStatement' && node.type === 'FunctionDeclaration' && node.id.name === id.name) return true;
      if (isFunction(up) && this.evaluates(up)) return true;
    }
    return false;
  }
  evaluates(func) {
    if (func.$eval === undefined) {
      const strict = n => { for (let f = n; f; f = this.parents.get(f)) {
        const body = f.type === 'Program' ? f.body : isFunction(f) && f.body.type === 'BlockStatement' ? f.body.body : [];
        if (body.some(s => s.directive === 'use strict') || /^Class/.test(f.type)) return true; } return false; };
      const look = n => {
        if (n.type === 'CallExpression' && n.callee.type === 'Identifier' && n.callee.name === 'eval' && !n.optional && !strict(n)) return true;
        return Object.keys(n).some(k => !k.startsWith('$') && [].concat(n[k]).some(c => c && typeof c === 'object' && typeof c.type === 'string' && !isFunction(c) && look(c)));
      };
      Object.defineProperty(func, '$eval', {value: [...func.params, func.body].some(look), enumerable: false});
    }
    return func.$eval;
  }
  isModuleExports(n) {
    return n.type === 'MemberExpression' && n.object.type === 'Identifier' && n.object.name === 'module' && this.key(n) === 'exports';
  }
  key(n) { return n.computed ? (isString(n.property) ? n.property.value : null) : n.property.type === 'Identifier' ? n.property.name : null; }
  // exports = module.exports = …, module.exports = exports = …, var exports = module.exports
  staysTheSame(id) {
    let top = id;
    let up = this.parents.get(top);
    if (up.type === 'VariableDeclarator') {
      if (up.id !== id || !up.init) return false;
      top = up.init;
    } else if (up.type === 'AssignmentExpression' && up.operator === '=' && up.left === id) {
      top = up;
      while ((up = this.parents.get(top)).type === 'AssignmentExpression' && up.operator === '=' && up.right === top) top = up;
    } else return false;
    for (; top.type === 'AssignmentExpression' && top.operator === '='; top = top.right) if (this.isModuleExports(top.left)) return true;
    return this.isModuleExports(top);
  }
  own(id) { return this.wrapper.get(id) === true && !this.replaced.has(id.name); }
  isExports(n) { return n.type === 'Identifier' ? n.name === 'exports' && this.own(n) : this.isModuleExports(n) && this.own(n.object); }
  call(node, self) {
    const at = {parent: self, role: 'module'}, [first, second] = node.arguments;
    if (node.callee.type === 'Identifier' && node.callee.name === 'require' && isString(first) && this.own(node.callee))
      this.reader.taken(node, 'require', first.value, null, at);
    if (written(node.callee) === 'Object.defineProperty' && second && this.isExports(first) && this.wrapper.get(node.callee.object))
      this.reader.given(node, 'cjs', null, [[null, isString(second) ? second.value : '*']], at);
  }
  assignment(node, self) {
    if (node.operator !== '=' || node.left.type !== 'MemberExpression') return;
    let value = node.right;
    while (value.type === 'AssignmentExpression' && value.operator === '=') value = value.right;
    const local = value.type === 'Identifier' ? value.name : null;
    let names;
    if (this.isExports(node.left)) {
      names = value.type !== 'ObjectExpression' ? [[local, 'module.exports']] : value.properties
        .filter(p => !(p.type === 'Property' && !p.computed && !p.shorthand && !p.method && p.kind === 'init' && propertyKey(p) === '__proto__'))
        .map(p => p.type === 'SpreadElement' || p.computed ? [null, '*'] : [p.value.type === 'Identifier' ? p.value.name : null, propertyKey(p)]);
    } else if (this.isExports(node.left.object)) names = [[local, this.key(node.left) ?? '*']];
    if (names) this.reader.given(node, 'cjs', null, names, {parent: self, role: 'module'});
  }
}

// -- JSDoc (typescript) ----------------------------------------------------------------------------------------------
function docs(source) {
  if (!source.includes('/**')) return null;
  const file = ts.createSourceFile('x.js', source, ts.ScriptTarget.ESNext, true, ts.ScriptKind.JS), out = {};
  const holder = new Set(['FunctionDeclaration', 'FunctionExpression', 'ArrowFunction', 'MethodDeclaration', 'GetAccessor', 'SetAccessor', 'Constructor', 'ClassDeclaration', 'ClassExpression']);
  const start = node => {       // acorn's: without export / default
    const outside = (ts.canHaveModifiers(node) && ts.getModifiers(node) || []).filter(m => m.kind === ts.SyntaxKind.ExportKeyword || m.kind === ts.SyntaxKind.DefaultKeyword);
    return outside.length ? ts.skipTrivia(source, outside[outside.length - 1].end) : node.getStart(file, false);
  };
  (function visit(node) {
    if (holder.has(ts.SyntaxKind[node.kind])) {
      const found = ts.getJSDocCommentsAndTags(node).filter(d => d.kind === ts.SyntaxKind.JSDoc && !ts.isParameter(d.parent));
      // the nearest one; the last comment before a node is its own
      const text = found.length ? found[0].getText(file) : null;
      if (text !== null) {
        let line = '';
        for (const raw of text.slice(3, -2).split(/\r\n|[\n\r\u2028\u2029]/)) {
          line = raw.trim().replace(/^\*/, '').trim();
          if (line) break;
        }
        if (line && !line.startsWith('@')) out[start(node)] = line;
      }
    }
    ts.forEachChild(node, visit);
  })(file);
  return out;
}

const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = cases.map(c => {
  let reader;
  try { reader = new Reader(c.source, c.goal); } catch (e) {
    if (!(e instanceof SyntaxError)) throw e;
    return {ok: false, error: e.message};
  }
  if (reader.goal !== 'commonjs') (function walk(node, up) {     // import() anywhere: what is around it
    if (node.type === 'ImportExpression') Object.defineProperty(node, '$parents', {value: up, enumerable: false});
    for (const key of Object.keys(node)) {
      const v = node[key];
      if (v && typeof v === 'object') for (const x of Array.isArray(v) ? v : [v]) if (x && typeof x === 'object' && typeof x.type === 'string') walk(x, [node, ...up.slice(0, 3)]);
    }
  })(reader.tree, []);
  reader.read();
  // (a file that declares the name `arguments`: whose it is takes a scope analysis; V8 is asked by check_js_names.py)
  const own = reader.binds.some(b => reader.tokens.byStart.has(b[0]) && reader.tokens.list[reader.tokens.byStart.get(b[0])].value === 'arguments');
  if (own) for (const r of reader.rows) if (r[0] === 'Func' || r[0] === 'File') r[3].uses_arguments = null;
  return {ok: true, goal: reader.goal, rows: reader.rows, binds: reader.binds, lists: reader.lists, docs: docs(c.source)};
});
fs.writeFileSync(process.argv[3], JSON.stringify(out));
