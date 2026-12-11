_Alignas(16) char buf[32];
enum { A1 = __builtin_is_aligned(&buf[16], 16), A2 = __builtin_is_aligned(&buf[4], 8), A3 = __builtin_is_aligned(buf, 16) };
