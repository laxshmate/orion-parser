enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { struct in m0; char * m1[3]; unsigned m2 : 23 __attribute__((aligned(16))); float m3; int m4 : 32; long m5 : 64; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 64, ""); _Static_assert(_Alignof(struct r) == 16, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 36, "");
