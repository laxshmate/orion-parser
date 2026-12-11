enum {
  A1 = __builtin_popcount(0xff), A2 = __builtin_popcountl(-1L), A3 = __builtin_popcountll(0x8000000000000001ULL),
  A4 = __builtin_clz(1u), A5 = __builtin_clzl(1ul), A6 = __builtin_clzll(3ull), A7 = __builtin_clzs(1),
  A8 = __builtin_ctz(8), A9 = __builtin_ctzl(16ul), A10 = __builtin_ctzll(1ull << 40), A11 = __builtin_ctzs(256),
  A12 = __builtin_ffs(0), A13 = __builtin_ffs(12), A14 = __builtin_ffsl(1L << 33), A15 = __builtin_ffsll(-1LL),
  A16 = __builtin_parity(7), A17 = __builtin_parityl(3L), A18 = __builtin_parityll(1LL),
  A19 = __builtin_clrsb(0), A20 = __builtin_clrsb(-1), A21 = __builtin_clrsb(1), A22 = __builtin_clrsbl(255L),
  A23 = __builtin_clrsbll(-256LL),
  A24 = __builtin_bswap16(0x1234), A25 = (int)__builtin_bswap32(0x12345678), A26 = (int)(__builtin_bswap64(0x1122334455667788ULL) >> 32),
  A27 = __builtin_bitreverse8(1), A28 = __builtin_bitreverse16(1), A29 = (int)__builtin_bitreverse32(1),
  A30 = (int)(__builtin_bitreverse64(1) >> 40),
  A31 = __builtin_rotateleft8(0x81, 1), A32 = __builtin_rotateleft16(0x8001, 4), A33 = (int)__builtin_rotateleft32(1, 33),
  A34 = (int)__builtin_rotateleft64(1, 65), A35 = __builtin_rotateright8(1, 1), A36 = __builtin_rotateright16(1, 1),
  A37 = (int)__builtin_rotateright32(2, 1), A38 = (int)(__builtin_rotateright64(1, 1) >> 40),
  A39 = __builtin_popcount(-1), A40 = __builtin_clz(-1), A41 = __builtin_ffs(-2147483647 - 1)
};
