enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(1)
struct __attribute__((ms_struct)) r { int m0 : 5; _Bool m1 : 1 __attribute__((aligned(4))); int m2 : 5; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 9, ""); _Static_assert(_Alignof(struct r) == 1, "");
