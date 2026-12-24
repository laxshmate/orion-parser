enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(1)
struct __attribute__((ms_struct)) r { long double m0[2] __attribute__((aligned(2))); unsigned char m1 : 8; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 33, ""); _Static_assert(_Alignof(struct r) == 1, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, "");
