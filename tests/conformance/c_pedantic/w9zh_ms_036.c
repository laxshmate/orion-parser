enum e { E0 }; struct in { char a; short b; }; typedef double D4 __attribute__((aligned(4))); typedef long long L2 __attribute__((aligned(2))); 
#pragma pack(4)
struct __attribute__((ms_struct)) r { _Bool : 0 __attribute__((aligned(16))); char m1 : 4 __attribute__((aligned(4))); long long : 40 __attribute__((aligned(4))); int m3 : 30 __attribute__((aligned(16))); int m4 : 15; };
#pragma pack()
  _Static_assert(sizeof(struct r) == 32, ""); _Static_assert(_Alignof(struct r) == 16, "");
