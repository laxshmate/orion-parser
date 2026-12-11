enum { C1 = (int)__real__ __builtin_complex(3.0, 4.0), C2 = (int)__imag__ __builtin_complex(3.0, 4.0),
       C3 = (int)__builtin_complex(5.0, 1.0), C4 = !!__builtin_complex(0.0, 1.0), C5 = __builtin_complex(1.0, 2.0) == __builtin_complex(1.0, 2.0),
       C6 = (int)__real__ 2.5, C7 = (int)__imag__ 2.5, C8 = __real__ 7, C9 = __imag__ 7 };
