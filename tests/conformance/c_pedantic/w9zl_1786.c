typedef enum t { A0 = 8 } t; int (*f)(int x __attribute__((aligned(sizeof(struct t)))), _Atomic(enum t) *y);
