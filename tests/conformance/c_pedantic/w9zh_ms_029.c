enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { unsigned : 32; long long m1; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 16, ""); _Static_assert(_Alignof(struct r) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 8, "");
