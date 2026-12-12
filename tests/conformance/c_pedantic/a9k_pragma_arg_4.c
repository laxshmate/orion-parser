#define ID(x) x x
ID(_Pragma("pack(push,1)"))
struct S { char c; int i; };
#pragma pack(pop)
#pragma pack(pop)
_Static_assert(sizeof(struct S) == 5, "p");
