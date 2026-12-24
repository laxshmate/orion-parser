enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct, aligned(8))) r { short m0 : 16; long long m1 : 17 __attribute__((aligned(16))); short m2 : 14 __attribute__((aligned(16))); _Bool m3; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 16, ""); _Static_assert(_Alignof(struct r) == 8, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 14, "");
