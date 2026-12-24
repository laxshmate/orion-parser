enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
union __attribute__((ms_struct, aligned(8))) r { _Bool m0; int m1 : 20 __attribute__((aligned(4))); long m2 : 16; };
#pragma pack()
  _Static_assert(sizeof(union r) == 8, ""); _Static_assert(_Alignof(union r) == 8, ""); _Static_assert(__builtin_offsetof(union r, m0) == 0, "");
