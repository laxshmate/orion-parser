struct S { char c; int a[4]; } gs;
enum { E1 = (char *)&gs.a[2] - (char *)&gs };
