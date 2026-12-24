enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
struct __attribute__((ms_struct)) r { enum e m0 : 17; struct in m1[3] __attribute__((aligned(8))); enum e m2 : 5; long long : 64 __attribute__((aligned(16))); enum e m4 : 29 __attribute__((aligned(16))); long long m5 : 64 __attribute__((aligned(4))); };
#pragma pack()
  _Static_assert(sizeof(struct r) == 40, ""); _Static_assert(_Alignof(struct r) == 2, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 4, "");
