void f(int n) { char s[] = _Generic(n, struct q { int a; } *: 0, int: "x"); struct q v; }
