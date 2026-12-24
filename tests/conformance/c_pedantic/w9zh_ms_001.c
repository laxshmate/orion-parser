enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(2)
struct __attribute__((ms_struct)) r { char : 8; enum e m1 : 25; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 6, ""); _Static_assert(_Alignof(struct r) == 2, "");
