// Vector expressions Clang rejects (audit9 T): a logical operator on GNU vectors, a size mismatch.
typedef int v4 __attribute__((vector_size(16)));
typedef int v2 __attribute__((vector_size(8)));
int bad(v4 a, v2 b) { return (a && a)[0] + (a + b)[0]; }
