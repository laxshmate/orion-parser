typedef long double vld __attribute__((vector_size(32)));
enum { S = sizeof(vld), A = _Alignof(vld) };
