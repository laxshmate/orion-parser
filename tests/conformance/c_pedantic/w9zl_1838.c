#pragma clang diagnostic error "-Wpedantic"
union t { int c; long d; }; enum t { A = 8 } x __attribute__((section("struct t"), aligned(sizeof(struct s { int i; }) * 2)));
