enum {
  S1 = (int)__builtin_copysign(1.0, -__builtin_nan("") + 1.0), S2 = (int)__builtin_copysign(1.0, 0.0 / 0.0),
  S3 = (int)__builtin_copysign(1.0, __builtin_inf() - __builtin_inf()), S4 = (int)__builtin_copysign(1.0, -__builtin_nan("")),
  S5 = (int)__builtin_copysign(1.0, 1.0 - -__builtin_nan("")), S6 = (int)__builtin_copysign(1.0, -0.0 * 5.0),
  S7 = (int)__builtin_copysign(1.0, -0.0 + 0.0), S8 = (int)__builtin_copysign(1.0, -0.0 - 0.0), S9 = (int)__builtin_copysign(1.0, 0.0 * __builtin_inf()),
  S10 = (int)__builtin_copysign(1.0, -__builtin_nan("") * 2.0), S11 = (int)__builtin_copysign(1.0, 2.0 * -__builtin_nan("")),
  S12 = (int)__builtin_copysign(1.0, (float)-__builtin_nan("")), S13 = (int)__builtin_copysign(1.0, -1.0 / __builtin_inf()),
  S14 = (int)__builtin_copysign(1.0, __builtin_fmax(-0.0, 0.0)), S15 = (int)__builtin_copysign(1.0, __builtin_fmin(0.0, -0.0)),
  S16 = (int)__builtin_copysign(1.0, 2.0 - -__builtin_nan(""))
};
