struct q; struct q f(int a); struct q { int x; }; struct q f(int a) { struct q r = {a}; return r; }
