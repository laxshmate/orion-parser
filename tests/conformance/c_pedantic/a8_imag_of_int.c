enum { X = __builtin_isnan(__imag__ (7)) * 8 + __builtin_signbit(__imag__ (7)) };
