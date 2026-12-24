typedef struct q FILE; int fprintf(struct q *restrict, const char *restrict, ...); void f(int *p) { fprintf(0, "%p", p); }
