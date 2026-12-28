int x __attribute__((aligned(sizeof(int __attribute__((vector_size(16))))))); _Static_assert(__alignof__(x) == 16, "");
