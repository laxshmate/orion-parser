typedef int v4si __attribute__((vector_size(16)));
struct S { v4si v; } s = { .v = { [0] = 1 } };
