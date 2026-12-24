enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { long m0 : 60; int m1; short : 4; short m3[3]; long long m4 : 64 __attribute__((aligned(16))); };
#pragma pack()
  _Static_assert(sizeof(struct r) == 28, ""); _Static_assert(_Alignof(struct r) == 4, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 14, "");
