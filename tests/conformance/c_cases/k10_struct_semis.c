struct S { int a;; int b; ; };
union U { ; int x; };
int f(struct S *s, union U *u) { struct { int c;; } l = {1}; return s->a + s->b + u->x + l.c; }
