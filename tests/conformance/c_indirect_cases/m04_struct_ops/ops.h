struct ops { int (*cb)(int); };
extern const struct ops A, B;
int call_a(int);
