typedef int di_int __attribute__((mode(DI)));
typedef unsigned qi_u __attribute__((mode(QI)));
struct S { qi_u a; di_int b; qi_u c; };
di_int arr[5];
enum { SS = sizeof(struct S), OB = __builtin_offsetof(struct S, b), SA = sizeof arr };
