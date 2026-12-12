#define ID(x) x
ID(struct T { char c; int i; }; _Pragma("pack(push,1)"))
struct S { char c; int i; };
_Static_assert(sizeof(struct T) == 8 && sizeof(struct S) == 5, "p");
