enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { struct in m0; long long : 64 __attribute__((aligned(16))); void * m2; short m3 : 14; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 48, ""); _Static_assert(_Alignof(struct r) == 16, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 24, "");
