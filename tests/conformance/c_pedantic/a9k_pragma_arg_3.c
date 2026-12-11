#define ID(x) x
#define PS "pack(push,2)"
ID(_Pragma(PS) struct S { char c; int i; }; _Pragma("pack(pop)"))
_Static_assert(sizeof(struct S) == 6, "p");
