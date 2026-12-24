enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { long long m0; enum e m1 : 17; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 12, ""); _Static_assert(_Alignof(struct r) == 4, ""); _Static_assert(__builtin_offsetof(struct r, m0) == 0, "");
