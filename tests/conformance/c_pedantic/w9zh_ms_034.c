enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { char m0 : 8 __attribute__((packed)); struct in m1; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 6, ""); _Static_assert(_Alignof(struct r) == 2, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 2, "");
