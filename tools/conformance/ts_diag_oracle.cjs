// First syntax diagnostic and typescript-estree tree of TypeScript 5.9.3, for check_ts_diag_variants.py.
// stdin: [{name, source}].  One JSON line per case: {diagnostics: [[code, start, length]], ast}.
// The source file is created with the compiler's own module detection, as tsc does.
'use strict';
const ts = require('typescript');
const {astConverter} = require(require('node:path').join(__dirname,
    'node_modules/@typescript-eslint/typescript-estree/dist/ast-converter.js'));
if (ts.version !== '5.9.3') throw new Error('Unexpected compiler version');
const replacer = (key, value) => key === 'parent' ? undefined
    : typeof value === 'bigint' ? {$bigint: value.toString()} : value instanceof RegExp ? {$regexp: true} : value;
for (const {name, source} of JSON.parse(require('node:fs').readFileSync(0, 'utf8'))) {
    const options = {target: ts.ScriptTarget.ESNext};
    const file = ts.createSourceFile(name, source, {
        languageVersion: ts.ScriptTarget.ESNext,
        impliedNodeFormat: ts.getImpliedNodeFormatForFile(name, undefined, ts.sys, options),
        setExternalModuleIndicator: ts.getSetExternalModuleIndicator(options)
    }, true);
    const diagnostics = file.parseDiagnostics.map(d => [d.code, d.start, d.length]);
    const ast = diagnostics.length ? null : astConverter(file, {allowInvalidAST: true, errorOnUnknownASTType: false,
        range: true, loc: true, tokens: true, comment: true, suppressDeprecatedPropertyWarnings: true}, false).estree;
    process.stdout.write(JSON.stringify({diagnostics, ast}, replacer) + '\n');
}
