struct P {
  int kind;
  union { int i; float f; struct { short lo, hi; }; };
  struct { int a; union { char c; long l; }; };
};
int f(struct P *p) { return p->i + p->lo + p->hi + p->a + p->c + (int)p->l + (int)p->f; }
int g(void) { struct P p = { .kind = 1, .i = 2, .a = 3, .c = 4 }; return f(&p); }
int h(void) { struct P q = { .lo = 1, .hi = 2, .l = 3 }; struct P r[2] = { [1].i = 5, [0].kind = 1 }; return f(&q) + f(r); }
