enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
union __attribute__((ms_struct)) r { long m0 : 8; char : 1 __attribute__((packed)); int : 25; long long : 47; };
#pragma pack()
  _Static_assert(sizeof(union r) == 8, ""); _Static_assert(_Alignof(union r) == 1, "");
