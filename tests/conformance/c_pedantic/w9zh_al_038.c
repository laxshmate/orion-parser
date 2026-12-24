int a[2]; int b __attribute__((aligned(&a[1] - &a[0])));
