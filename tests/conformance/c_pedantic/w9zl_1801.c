typedef struct t { int b; } t; int f(int x __attribute__((aligned(_Alignof(enum t *))))); union t *g;
