_Alignas(sizeof(int) * 2) int a; int k[_Alignof(a) == 8 ? 1 : -1];
