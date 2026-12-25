// How does Node read these files?  Nothing is executed.
//   node --experimental-vm-modules js_module_format.cjs < one JSON path per line > one JSON object per line
// {format, error, commonjs, module}: the format Node's own loader settles on (module.registerHooks; the source is then
// replaced by an empty one), or the error it stops with, and V8's messages when the file is only compiled as the body
// of the CommonJS wrapper and as a module (null: it compiles).
'use strict';
const fs = require('node:fs'), nodeModule = require('node:module'), vm = require('node:vm');
const {pathToFileURL} = require('node:url');
const parameters = ['exports', 'require', 'module', '__filename', '__dirname'];
let current, record;
nodeModule.registerHooks({load(url, context, next) {
  if (url !== current) return next(url, context);
  try { record = {format: next(url, context).format}; } catch (error) { record = {format: null, error: `${error.code || error.name}`}; }
  return {format: 'commonjs', source: '', shortCircuit: true};
}});
const message = compile => { try { compile(); return null; } catch (error) { return String(error.message); } };
(async () => {
  for (const line of fs.readFileSync(0, 'utf8').split('\n').filter(Boolean)) {
    const file = JSON.parse(line), source = fs.readFileSync(file, 'utf8');
    current = pathToFileURL(file).href;
    record = null;
    try { await import(current); } catch (error) { record ??= {format: null, error: `${error.code || error.name}`}; }
    process.stdout.write(JSON.stringify({...record, commonjs: message(() => vm.compileFunction(source, parameters)),
      module: message(() => new vm.SourceTextModule(source))}) + '\n');
  }
})();
