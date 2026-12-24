enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(1)
struct __attribute__((ms_struct)) r { long long : 57; unsigned char : 8 __attribute__((aligned(4))); long m2 : 32; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 17, ""); _Static_assert(_Alignof(struct r) == 1, "");
