// node tsc_nodes.cjs FILE : tsc's own tree (ts.createSourceFile) as [kind, start, end] for the kinds check_tsc_nodes.py compares.
'use strict';
const fs = require('node:fs');
const ts = require('typescript');
const file = process.argv[2];
const sf = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.ESNext, true);
const K = ts.SyntaxKind;
const names = new Map([
  [K.Identifier, 'Identifier'], [K.PrivateIdentifier, 'PrivateIdentifier'],
  [K.StringLiteral, 'Literal'], [K.NumericLiteral, 'Literal'], [K.BigIntLiteral, 'Literal'],
  [K.RegularExpressionLiteral, 'Literal'], [K.NoSubstitutionTemplateLiteral, 'TemplateLiteral'],
  [K.InterfaceDeclaration, 'TSInterfaceDeclaration'], [K.TypeAliasDeclaration, 'TSTypeAliasDeclaration'],
  [K.EnumDeclaration, 'TSEnumDeclaration'], [K.ClassDeclaration, 'ClassDeclaration'], [K.FunctionDeclaration, 'FunctionDeclaration'],
]);
const out = [];
(function visit(n) {
  const name = names.get(n.kind);
  if (name) out.push([name, n.getStart(sf), n.end]);
  ts.forEachChild(n, visit);
})(sf);
process.stdout.write(JSON.stringify({diagnostics: sf.parseDiagnostics.length, nodes: out}));
