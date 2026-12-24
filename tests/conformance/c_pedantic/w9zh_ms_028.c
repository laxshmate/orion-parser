enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { void * m0[3]; int m1 : 32; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 32, ""); _Static_assert(_Alignof(struct r) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, "");
