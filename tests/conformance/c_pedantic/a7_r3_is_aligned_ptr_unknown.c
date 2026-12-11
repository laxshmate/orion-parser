char buf[32];
enum { A1 = __builtin_is_aligned(&buf[16], 64) };
