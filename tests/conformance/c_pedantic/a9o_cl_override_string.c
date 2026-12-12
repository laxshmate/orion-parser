struct S { char n[4]; int k; }; struct T { struct S s[2]; int z; }; struct W { int a; char n[4]; int k; }; struct M { char n[4]; char m[4]; int k; };
enum { V = (struct S){ .n = "ab", .n[1] = 'z' }.k };
