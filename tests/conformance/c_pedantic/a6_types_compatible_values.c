int tasks[8]; typedef int T; const int ci; struct S { int a; }; enum E { e1 };
enum { k1 = __builtin_types_compatible_p(int[8], int *), k2 = __builtin_types_compatible_p(typeof(tasks), int[8]),
 k3 = __builtin_types_compatible_p(T, int), k4 = __builtin_types_compatible_p(const int, int), k5 = __builtin_types_compatible_p(typeof(ci), int),
 k6 = __builtin_types_compatible_p(long, long long), k7 = __builtin_types_compatible_p(enum E, unsigned), k8 = __builtin_types_compatible_p(int[], int[3]),
 k9 = __builtin_types_compatible_p(const int *, int *), k10 = __builtin_types_compatible_p(char, signed char), k11 = __builtin_types_compatible_p(struct S, struct S),
 k12 = __builtin_types_compatible_p(typeof(&tasks[0]), int *), k13 = __builtin_types_compatible_p(int (*)(void), int (*)()), k14 = __builtin_types_compatible_p(const int[2], int[2]) };
_Static_assert(k1 == 0, "k1");
_Static_assert(k2 == 1, "k2");
_Static_assert(k3 == 1, "k3");
_Static_assert(k4 == 1, "k4");
_Static_assert(k5 == 1, "k5");
_Static_assert(k6 == 0, "k6");
_Static_assert(k7 == 1, "k7");
_Static_assert(k8 == 1, "k8");
_Static_assert(k9 == 0, "k9");
_Static_assert(k10 == 0, "k10");
_Static_assert(k11 == 1, "k11");
_Static_assert(k12 == 1, "k12");
_Static_assert(k13 == 1, "k13");
_Static_assert(k14 == 1, "k14");
