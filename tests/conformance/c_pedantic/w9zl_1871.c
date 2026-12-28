#pragma clang diagnostic ignored "-Wgnu"
struct t; enum t { A = 8 } x __attribute__((assume_aligned(__builtin_types_compatible_p(enum t, unsigned) * 8)));
