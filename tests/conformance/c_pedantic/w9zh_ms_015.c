enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(1)
union __attribute__((ms_struct)) r { _Bool m0 : 1; long long m1 : 31 __attribute__((packed)); int m2[3]; unsigned char m3 : 7; enum e m4 : 27; };
#pragma pack()
  _Static_assert(sizeof(union r) == 12, ""); _Static_assert(_Alignof(union r) == 1, ""); _Static_assert(__builtin_offsetof(union r, m2) == 0, "");
