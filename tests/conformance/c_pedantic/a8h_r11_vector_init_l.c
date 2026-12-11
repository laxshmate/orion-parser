typedef int v2si __attribute__((vector_size(8)));
struct T { v2si a, b; } t = { { 1, 2 }, 3, 4, 5 };
