typedef enum t { A0 = 8 } t; struct z { union t { int a; long b; } i; int x __attribute__((vector_size(__builtin_types_compatible_p(enum t, unsigned) * 8))); };
