enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { unsigned m0 : 22 __attribute__((packed)); };
#pragma pack()
  _Static_assert(sizeof(struct r) == 4, ""); _Static_assert(_Alignof(struct r) == 4, "");
