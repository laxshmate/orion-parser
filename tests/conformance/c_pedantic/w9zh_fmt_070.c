typedef int FILE; int fprintf(FILE *, const char *, ...); void f(int *p, FILE *q) { fprintf(q, "%p", p); }
