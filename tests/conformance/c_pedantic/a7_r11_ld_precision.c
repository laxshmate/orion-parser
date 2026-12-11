enum {
  P63 = (1.0L + 0x1p-63L) != 1.0L, P64 = (1.0L + 0x1p-64L) != 1.0L, P112 = (1.0L + 0x1p-112L) != 1.0L,
  P53 = (1.0L + 0x1p-53L) != 1.0L, TINY = 1e-4000L > 0, HUGE = 1e4000L > 1e308L, DEN = 0x1p-16445L > 0,
  DEN2 = 0x1p-16446L > 0, Q = 0x1p-16494L > 0, THIRD = (long long)((1.0L / 3) * 0x1p62L),
  SZ = sizeof(long double), F1 = 0.1f + 0.2f == 0.3f, F2 = (float)16777217 == 16777216.0f,
  F3 = (long long)((0.1f * 3) * 0x1p40), D1 = 0.1 + 0.2 == 0.3, L1 = 0.1L + 0.2L == 0.3L,
  M1 = (long long)(1e-5L * 1e5L * 0x1p62L), C1 = __builtin_isinf(1e4000L), C2 = __builtin_issubnormal(0x1p-16382L / 2)
};
