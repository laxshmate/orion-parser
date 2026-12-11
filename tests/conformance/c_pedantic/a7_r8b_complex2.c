enum { C1 = (int)(__builtin_complex(1.0, 2.0) * __builtin_complex(3.0, 4.0)) , C2 = (int)__imag__ (__builtin_complex(1.0, 2.0) + __builtin_complex(3.0, 4.0)),
       C3 = __builtin_complex(1.0, 2.0) != __builtin_complex(1.0, 3.0), C4 = (int)__imag__ -__builtin_complex(1.0, 2.0) };
