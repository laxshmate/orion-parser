from lib import F
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_diag_variants.py"); r=f.r
r('''"type A = { a: 1, b?(): 2; get c(): 3; -readonly [k in K]-?: 4 };"]''','''"type A = { a: 1, b?(): 2; get c(): 3; -readonly [k in K]-?: 4 };",
    "export as namespace a; import type { type as b, type c as d } from 'm';", "class A extends new B<T> { [public out]: T; static { declare; } }", "type A = { +readonly [K in B as C]: asserts };",
    "function f(static: A): asserts static is B { await using a = b; }", "import type a = require('m'); import defer * as b from 'm';"]''')
r('''"declare a; declare b", ''','''"declare a; declare b", "export as const a = { b: await /x/ };", ''')
f.w()
