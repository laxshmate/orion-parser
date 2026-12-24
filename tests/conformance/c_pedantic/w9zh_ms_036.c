enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
union __attribute__((ms_struct, packed)) r { unsigned char m0 : 8; _Complex double m1; int m2 : 32; unsigned char m3 : 7 __attribute__((packed)); };
#pragma pack()
  _Static_assert(sizeof(union r) == 16, ""); _Static_assert(_Alignof(union r) == 1, ""); _Static_assert(__builtin_offsetof(union r, m1) == 0, "");
