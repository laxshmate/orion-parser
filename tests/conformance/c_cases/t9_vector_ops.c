// Vector types (GNU vector_size, ext_vector_type): the operators Clang accepts (audit9 T).
typedef int v4 __attribute__((vector_size(16)));
typedef float f4 __attribute__((vector_size(16)));
typedef int e4 __attribute__((ext_vector_type(4)));
typedef float ef4 __attribute__((ext_vector_type(4)));
v4 add(v4 a, v4 b) { return a + b * 2 - (a << 1) + (a & b) + (a == b); }
f4 mix(f4 a, int i) { return i ? a * 2.0f : a / a; }
int pick(v4 a, int i) { a[i] = 1; return a[0] + a[i]; }
e4 swizzle(e4 a, ef4 f) {
  e4 b = a.wzyx + a.xyzw;
  b.xy = a.zw;
  b = (e4)f + 1;
  return b + (e4){1, 2, 3, 4} + a.hi.xyxy + (a.x ? a : b);
}
long long cast(v4 a) { return ((long long *)&a)[1] + (long long)(__attribute__((vector_size(8))) int){1, 2}; }
unsigned long count(v4 a) { return __builtin_vectorelements(a) + sizeof(a); }
