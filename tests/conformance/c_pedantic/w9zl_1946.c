struct t { int b; }; int f(int x __attribute__((vector_size(sizeof(enum t (*)(enum t))))));
