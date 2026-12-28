enum { QQ = sizeof(int __attribute__((vector_size(16)))) == 16 ? 1 : -1 }; int a[QQ];
