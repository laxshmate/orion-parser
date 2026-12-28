struct t { int b; }; struct z { struct t { int a; } i; int x __attribute__((vector_size(_Alignof(struct t)))); };
