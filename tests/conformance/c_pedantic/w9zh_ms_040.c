enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(1)
struct __attribute__((ms_struct)) r { long m0 : 6; enum e m1 : 3; long m2 : 39; unsigned char m3 : 8 __attribute__((packed)); };
#pragma pack()
  _Static_assert(sizeof(struct r) == 21, ""); _Static_assert(_Alignof(struct r) == 1, "");
