enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { unsigned char : 0; short : 14; long m2 : 39; unsigned : 32; long long m4 : 32 __attribute__((packed)); char m5 : 8; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 28, ""); _Static_assert(_Alignof(struct r) == 4, "");
