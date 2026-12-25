struct l { int (*log)(const char *, ...) __attribute__((format(printf, 1, 2))); int a[-1]; }; void f(struct l *s, int *p) { s->log("%p", p); }
