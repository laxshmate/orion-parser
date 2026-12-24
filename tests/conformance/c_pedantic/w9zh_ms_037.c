enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma ms_struct on

#pragma pack(4)
struct r { unsigned char m0 : 7; struct in m1[3]; L2 m2[3]; D4 m3; void * m4[3]; };
#pragma pack()

#pragma ms_struct off
  _Static_assert(sizeof(struct r) == 72, ""); _Static_assert(_Alignof(struct r) == 4, ""); _Static_assert(__builtin_offsetof(struct r, m1) == 2, ""); _Static_assert(__builtin_offsetof(struct r, m2) == 16, ""); _Static_assert(__builtin_offsetof(struct r, m3) == 40, ""); _Static_assert(__builtin_offsetof(struct r, m4) == 48, "");
