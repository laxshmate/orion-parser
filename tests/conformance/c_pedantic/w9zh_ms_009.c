enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { double m0[2]; enum e m1 : 10 __attribute__((aligned(16))); long m2 : 31; _Bool m3 : 1; _Bool m4 : 1; enum e m5 : 23; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 48, ""); _Static_assert(_Alignof(struct r) == 16, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, "");
