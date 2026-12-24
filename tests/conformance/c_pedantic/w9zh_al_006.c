_Alignas(1 << 31) char a; int k[_Alignof(a) != 1 ? 1 : -1];
