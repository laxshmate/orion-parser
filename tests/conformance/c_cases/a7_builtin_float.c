enum {
  F1 = __builtin_isinf(__builtin_inf()), F2 = __builtin_isnan(__builtin_nan("")), F3 = __builtin_isfinite(1.0),
  F4 = __builtin_isnormal(1.0), F5 = __builtin_isnormal(1e-310), F6 = __builtin_issubnormal(1e-310),
  F7 = __builtin_iszero(-0.0), F8 = __builtin_isinf_sign(-__builtin_inf()), F9 = __builtin_issignaling(__builtin_nans("")),
  F10 = __builtin_fpclassify(10, 11, 12, 13, 14, 0.0), F11 = __builtin_fpclassify(10, 11, 12, 13, 14, 1.0),
  F12 = __builtin_isfpclass(1.0, 0x100), F13 = (int)__builtin_fabs(-3.5), F14 = (int)__builtin_copysign(2.0, -1.0),
  F15 = (int)__builtin_fmax(1.0, 7.0), F16 = (int)__builtin_fmin(1.0, 7.0), F17 = __builtin_isinf(__builtin_huge_valf()),
  F18 = __builtin_isnormal(1e-40f), F19 = __builtin_isnan(__builtin_nan("0x12")), F20 = __builtin_isinf(__builtin_infl()),
  F21 = (int)__builtin_fmax(__builtin_nan(""), 3.0), F22 = __builtin_issubnormal(1e-40f), F23 = __builtin_isfpclass(-0.0, 0x20)
};
