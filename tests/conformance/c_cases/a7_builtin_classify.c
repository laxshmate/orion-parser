struct S { int a; }; union U { int a; }; enum E { E0 };
void fn(void);
int arr[3];
enum {
  C1 = __builtin_classify_type(0), C2 = __builtin_classify_type((void *)0), C3 = __builtin_classify_type(1.0),
  C4 = __builtin_classify_type(1.0f), C5 = __builtin_classify_type('a'), C6 = __builtin_classify_type((char)1),
  C7 = __builtin_classify_type((_Bool)1), C8 = __builtin_classify_type(E0), C9 = __builtin_classify_type(arr),
  C10 = __builtin_classify_type(fn), C11 = __builtin_classify_type("abc"), C12 = __builtin_classify_type(1L),
  C13 = __builtin_classify_type((enum E)0), C14 = __builtin_classify_type(1.0L), C15 = __builtin_classify_type((short)1),
  C16 = __builtin_classify_type(&arr)
};
struct S gs; union U gu;
enum { C17 = __builtin_classify_type(gs), C18 = __builtin_classify_type(gu), C19 = __builtin_classify_type((_Complex double)1) };
