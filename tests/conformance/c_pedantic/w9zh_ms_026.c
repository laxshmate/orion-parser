enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { long m0 : 33; void * m1[3]; double m2[3]; long m3 : 45; unsigned char m4 : 3; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 72, ""); _Static_assert(_Alignof(struct r) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 32, "");
