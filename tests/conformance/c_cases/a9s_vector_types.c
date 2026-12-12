/* vector types as full types: redeclarations, __builtin_vectorelements of a type and of an expression, the
   __NSConstantString of a CFString builtin (audit9 S) */
typedef int v4si __attribute__((vector_size(16)));
typedef int e4si __attribute__((ext_vector_type(4)));
typedef float v4sf __attribute__((vector_size(16)));
typedef _Float16 v8h __attribute__((vector_size(16)));
v4si twice(v4si);
e4si twice(e4si);
v4sf scale(v4sf, float);
v4sf scale(v4sf, float);
enum { N4 = __builtin_vectorelements(v4si), N8 = __builtin_vectorelements(v8h) };
int arr[__builtin_vectorelements(e4si) + 1];
_Static_assert(N4 == 4 && N8 == 8 && sizeof(arr) / sizeof(int) == 5, "");
v4si twice(v4si a) { return a + a; }
unsigned long count(v4sf x) { return __builtin_vectorelements(x) + __builtin_vectorelements(v4si); }
const __NSConstantString *cfstring(void) { return __builtin___NSStringMakeConstantString("abc"); }
