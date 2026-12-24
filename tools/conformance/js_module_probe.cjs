// Preloaded with `node --require` by check_js_module_kind.py: how did Node compile the file named in $ORION_PROBE?
// The inspector reports every compilation with `isModule`, so the last one is the reading Node settled on.
// Writes one line "PROBE [[parsed, isModule], ...]" to stderr at exit.
'use strict';
const inspector = require('node:inspector');
const {pathToFileURL} = require('node:url');
const target = process.env.ORION_PROBE;
const names = new Set([target, pathToFileURL(target).href]);
const seen = [];
const session = new inspector.Session();
session.connect();
session.on('Debugger.scriptParsed', m => { if (names.has(m.params.url)) seen.push([true, m.params.isModule]); });
session.on('Debugger.scriptFailedToParse', m => { if (names.has(m.params.url)) seen.push([false, m.params.isModule]); });
session.post('Debugger.enable');
process.on('exit', () => require('node:fs').writeSync(2, '\nPROBE ' + JSON.stringify(seen) + '\n'));
