#pragma clang diagnostic error "-Wc2x-extensions"
int a[3] = { [0 ... 1] = 1 };
