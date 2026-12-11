typedef int v4si __attribute__((vector_size(16)));
struct S { v4si v; int z; } s = { 1, 2, 3, 4, 5, 6 };
