enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on

#pragma pack(4)
struct r { long m0 : 29 __attribute__((packed)); char m1 : 1 __attribute__((aligned(16))); struct in m2[2]; };
#pragma pack()

#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 20, ""); _Static_assert(_Alignof(struct r) == 4, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 10, "");
