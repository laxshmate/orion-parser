enum { N = 2 }; typedef int T; int b __attribute__((aligned(sizeof(T[N])))); int k[_Alignof(b) == 8 ? 1 : -1];
