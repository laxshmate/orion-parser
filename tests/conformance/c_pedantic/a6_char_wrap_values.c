enum {
  M1 = 'ab', M2 = 'abcd', M3 = '\xff', M4 = '\377' + 0u > 0, M5 = L'\xffffffff' < 0,
  M6 = u'\xffff', M7 = U'\xffffffff' > 0, M8 = '\0' - 1, M9 = (unsigned char)-129,
  M10 = (int)(0xffffffffu + 2u), M11 = (int)(-1ll >> 40), M12 = (int)((unsigned long long)-1 >> 40),
  M13 = sizeof('a'), M14 = sizeof(u8"ab"), M15 = sizeof(L"ab"), M16 = sizeof(u"ab"),
  M17 = (int)(9223372036854775807LL / 1000000000000LL), M18 = -2147483647 - 1 < 0,
  M19 = (signed char)0x80 / 2, M20 = 07777 % 100, M21 = 0x1p4 > 15, M22 = (int)1e2
};
int arr[M13 + M14];
struct B { unsigned a : M13 + 1; signed b : (M20 & 7) + 1; };
int f(int x) {
  switch (x) { case 'ab': return 1; case (char)200: return 2; case -1u: return 3; case M10: return 4; }
  return 0;
}
int v[] = { M1, M2, M3, M4, M5, M6, M7, M8, M9, M10, M11, M12, M15, M16, M17, M18, M19, M21, M22 };
_Static_assert(M1 == 24930, "M1");
_Static_assert(M2 == 1633837924, "M2");
_Static_assert(M3 == -1, "M3");
_Static_assert(M4 == 1, "M4");
_Static_assert(M5 == 1, "M5");
_Static_assert(M6 == 65535, "M6");
_Static_assert(M7 == 1, "M7");
_Static_assert(M8 == -1, "M8");
_Static_assert(M9 == 127, "M9");
_Static_assert(M10 == 1, "M10");
_Static_assert(M11 == -1, "M11");
_Static_assert(M12 == 16777215, "M12");
_Static_assert(M13 == 4, "M13");
_Static_assert(M14 == 3, "M14");
_Static_assert(M15 == 12, "M15");
_Static_assert(M16 == 6, "M16");
_Static_assert(M17 == 9223372, "M17");
_Static_assert(M18 == 1, "M18");
_Static_assert(M19 == -64, "M19");
_Static_assert(M20 == 95, "M20");
_Static_assert(M21 == 1, "M21");
_Static_assert(M22 == 100, "M22");
