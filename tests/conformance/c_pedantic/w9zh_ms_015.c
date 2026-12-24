enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { char m0 : 3 __attribute__((aligned(16))); D4 m1[2]; unsigned char : 6; _Bool m3; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 32, ""); _Static_assert(_Alignof(struct r) == 16, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 25, "");
