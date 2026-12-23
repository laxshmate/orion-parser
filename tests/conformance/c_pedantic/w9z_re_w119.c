union q { int x; }; static union q f(int a) { union q r; r.x = a; return r; }
