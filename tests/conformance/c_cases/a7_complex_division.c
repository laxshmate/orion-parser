enum {
  D1 = (int)__real__ (__builtin_complex(1.0, 2.0) / __builtin_complex(3.0, 4.0) * 1000),
  D2 = (int)(__imag__ (__builtin_complex(1.0, 2.0) / __builtin_complex(3.0, 4.0)) * 1000),
  D3 = __builtin_isinf(__real__ (__builtin_complex(1.0, 2.0) / __builtin_complex(0.0, 0.0))),
  D4 = __builtin_isnan(__real__ (__builtin_complex(__builtin_inf(), 2.0) / __builtin_complex(__builtin_inf(), 0.0))),
  D5 = (int)(__real__ (__builtin_complex(1e300, 1e300) / __builtin_complex(1e300, 1e-300)) * 1000),
  D6 = (int)(__real__ (2.0 / __builtin_complex(0.0, 1.0)) * 10), D7 = (int)(__imag__ (2.0 / __builtin_complex(0.0, 1.0)) * 10),
  D8 = (int)(__real__ (__builtin_complex(4.0, 2.0) / 2.0)), D9 = __builtin_isinf(__real__ (__builtin_complex(__builtin_inf(), 1.0) / __builtin_complex(1.0, 1.0))),
  D10 = (int)(__real__ (__builtin_complex(1.0f, 2.0f) / __builtin_complex(3.0f, 4.0f)) * 1e6f),
  D11 = (long long)(__real__ (__builtin_complex(1.0L, 2.0L) / __builtin_complex(3.0L, 4.0L)) * 0x1p62L),
  D12 = (int)__real__ ((_Complex double)3 / (_Complex double)2 * 10),
  M1 = __builtin_isinf(__real__ (__builtin_complex(__builtin_inf(), __builtin_nan("")) * __builtin_complex(1.0, 1.0))),
  M2 = (int)(__imag__ (__builtin_complex(1.0, 2.0) * __builtin_complex(3.0, 4.0)))
};
