void f(int n){ void *p = &&L; L: ; { int a[n]; goto *p; } }
