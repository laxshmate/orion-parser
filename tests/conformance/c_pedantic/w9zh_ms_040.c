enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
struct __attribute__((ms_struct)) r { unsigned char m0 : 8; short m1 : 16; _Bool m2 : 1; L2 m3; enum e m4 : 25 __attribute__((aligned(16))); };
#pragma pack()
  _Static_assert(sizeof(struct r) == 18, ""); _Static_assert(_Alignof(struct r) == 2, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 6, "");
