enum {
  A = (long long)(0x1.fffffep127f / 0x1p100), B = __builtin_isinf(3.5e38f), C = __builtin_issubnormal(1e-40f),
  D = 1e-46f == 0, E = (long long)(1.000000059604644775390625f * 0x1p40), G = 0x1.0000011p0f == 0x1.000002p0f,
  H = 0x1.0000010p0f == 1.0f, I = 0x1.0000030p0f == 0x1.000004p0f
};
