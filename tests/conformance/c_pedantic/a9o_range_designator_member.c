struct S { int a[3]; };
enum { V = (struct S){ .a[0 ... 1] = 1 }.a[0] };
