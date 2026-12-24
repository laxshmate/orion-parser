enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
struct __attribute__((ms_struct, aligned(8))) r { int m0 : 19; char m1 : 1; struct in m2[2] __attribute__((aligned(8))); enum e m3 : 4 __attribute__((aligned(16))); unsigned char m4 : 2; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 24, ""); _Static_assert(_Alignof(struct r) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 6, "");
