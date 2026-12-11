#define ID(x) x
#define ID2(x) ID(x)
ID2(_Pragma("pack(push,1)") struct S { char c; int i; }; _Pragma("pack(pop)"))
_Static_assert(sizeof(struct S) == 5, "p");
