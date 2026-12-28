typedef struct t { int b; } t; int (*f)(int x[(sizeof(enum t)) + 1], const union t *y);
