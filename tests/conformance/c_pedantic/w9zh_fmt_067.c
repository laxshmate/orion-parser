struct s { int (*a)(const char *, ...) __attribute__((format(printf, 1, 2))); } v; void f(int *p) { (v.a)("%p", p); }
