/* redeclarations of builtins with their own types (audit9 Q): vectors, __float128, va_list, FILE */
typedef float v4sf __attribute__((vector_size(16)));
typedef short v8hi __attribute__((vector_size(16)));
typedef struct F FILE;
v4sf __builtin_ia32_vcvtph2ps(v8hi);
__float128 __builtin_acosf128(__float128);
int __builtin_vprintf(const char *, __builtin_va_list);
int __builtin_fprintf(FILE *, const char *, ...);
void _mm_clflush(const void *);
unsigned int _mm_getcsr(void);
int cell;
unsigned int csr(void) { _mm_clflush(&cell); return _mm_getcsr(); }
