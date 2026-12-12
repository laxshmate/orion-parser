struct S { char n[4]; int k; }; struct T { struct S s[2]; int z; }; struct U { unsigned char u[4]; signed char g[4]; int k; }; struct X { int a[4]; int k; }; struct Y { char n[2][4]; int k; }; typedef int wchar_t_; struct Z { __WCHAR_TYPE__ w[4]; int k; };
enum { V = (struct T){ .s[1].n[1] = 7, "xy", "zz" }.z };
