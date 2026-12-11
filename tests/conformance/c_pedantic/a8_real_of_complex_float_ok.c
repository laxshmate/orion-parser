enum { X = __builtin_isnan(__real__ (1.0 + 2.0i)) + __builtin_isnan(__imag__ 2.5f) };
