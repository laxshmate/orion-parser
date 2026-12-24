enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on

#pragma pack(2)
struct r { double m0 __attribute__((aligned(2))); struct in m1; _Bool m2 : 1; char m3 : 6; };
#pragma pack()

#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 14, ""); _Static_assert(_Alignof(struct r) == 2, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 8, "");
