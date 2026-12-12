typedef int v4si __attribute__((vector_size(16)));
typedef float e4f __attribute__((ext_vector_type(4)));
int g;
_Float16 h;
enum { A = sizeof(__builtin_alloca(4)), B = sizeof(__builtin_fabsf16(h)), C = sizeof(__builtin_bit_cast(long, 1.0)) };
enum { D = _Generic(__builtin_readcyclecounter(), unsigned long long: 1, default: 2) };
struct S { int a : sizeof(__sync_fetch_and_add(&g, 1)); };
int f(v4si v, e4f e) {
  enum { E = sizeof(v < v), F = sizeof(e.xy), G = sizeof(__builtin_reduce_add(v)) };
  switch (g) {
  case sizeof(__builtin_frame_address(0)):
    return E + F + G;
  }
  return __builtin_bit_cast(int, 1.0f) + A + B + C + D;
}
