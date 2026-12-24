struct xx; int fprintf(struct xx *, const char *, ...); void f(int *p, struct xx *q) { fprintf(q, "%p", p); }
