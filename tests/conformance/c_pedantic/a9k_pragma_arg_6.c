#define ID(x) x
#define STR(x) #x
ID(_Pragma(STR(pack(push,1))) struct S { char c; int i; };)
_Static_assert(sizeof(struct S) == 5, "p");
