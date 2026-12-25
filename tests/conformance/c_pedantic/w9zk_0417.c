#define Z(...) __VA_ARGS__
Z(int x __attribute__((aligned(8 8))); )
