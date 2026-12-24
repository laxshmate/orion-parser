enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on
struct r { unsigned char m0 : 8 __attribute__((aligned(16))); unsigned m1 : 19; };
#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 16, ""); _Static_assert(_Alignof(struct r) == 16, "");
