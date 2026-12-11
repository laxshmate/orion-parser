typedef int vd __attribute__((vector_size(16), aligned(32)));
enum { S = sizeof(vd), A = _Alignof(vd) };
