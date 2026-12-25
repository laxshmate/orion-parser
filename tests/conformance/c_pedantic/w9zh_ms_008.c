enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
struct __attribute__((ms_struct, packed)) r { char m0 : 8; long m1 : 39; struct in m2[2]; _Bool : 0 __attribute__((aligned(16))); long m4 : 12; char : 0; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 48, ""); _Static_assert(_Alignof(struct r) == 16, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 10, "");
