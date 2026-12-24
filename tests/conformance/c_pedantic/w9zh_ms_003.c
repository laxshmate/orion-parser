enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
struct __attribute__((ms_struct, packed)) r { long double m0[3] __attribute__((aligned(8))); struct in m1; long m2 : 39; long m3 : 1; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 60, ""); _Static_assert(_Alignof(struct r) == 2, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 48, "");
