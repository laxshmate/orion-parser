void f(void){ static int z; int a[4] = { [(long)&z - (long)&z] = 1 }; }
