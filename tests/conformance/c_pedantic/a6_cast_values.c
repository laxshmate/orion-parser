enum {
  C1 = (unsigned char)300,
  C2 = (signed char)200,
  C3 = (short)70000,
  C4 = (unsigned short)-1,
  C5 = (int)(unsigned)-1,
  C6 = (long long)(unsigned long long)-1 >> 63,
  C7 = (_Bool)256,
  C8 = (_Bool)0.5,
  C9 = (int)3.99,
  C10 = (int)-3.99,
  C11 = -1 / 2,
  C12 = -7 % 3,
  C13 = 7 % -3,
  C14 = (unsigned)-1 / 3 > 0,
  C15 = -1 < 0u,
  C16 = -1L < 0u,
  C17 = (char)-1 == -1,
  C18 = 1 ? 2 : (1 / 0),
  C19 = 0 && (1 / 0),
  C20 = sizeof(1 / 0),
  C21 = (int)(1.0 / 3 * 3 == 1),
  C22 = 0x7fffffff + 0u,
  C23 = (unsigned char)'\xff',
  C24 = '\377',
  C25 = L'\xffff' > 0,
  C26 = u'\xffff',
  C27 = (int)1e9 * 2 > 0
};
int v[] = { C1, C2, C3, C4, C5, C6, C7, C8, C9, C10, C11, C12, C13, C14, C15, C16, C17, C18, C19, C20, C21, C22, C23, C24, C25, C26, C27 };
_Static_assert(C1 == 44, "C1");
_Static_assert(C2 == -56, "C2");
_Static_assert(C3 == 4464, "C3");
_Static_assert(C4 == 65535, "C4");
_Static_assert(C5 == -1, "C5");
_Static_assert(C6 == -1, "C6");
_Static_assert(C7 == 1, "C7");
_Static_assert(C8 == 1, "C8");
_Static_assert(C9 == 3, "C9");
_Static_assert(C10 == -3, "C10");
_Static_assert(C11 == 0, "C11");
_Static_assert(C12 == -1, "C12");
_Static_assert(C13 == 1, "C13");
_Static_assert(C14 == 1, "C14");
_Static_assert(C15 == 0, "C15");
_Static_assert(C16 == 1, "C16");
_Static_assert(C17 == 1, "C17");
_Static_assert(C18 == 2, "C18");
_Static_assert(C19 == 0, "C19");
_Static_assert(C20 == 4, "C20");
_Static_assert(C21 == 1, "C21");
_Static_assert(C22 == 2147483647, "C22");
_Static_assert(C23 == 255, "C23");
_Static_assert(C24 == -1, "C24");
_Static_assert(C25 == 1, "C25");
_Static_assert(C26 == 65535, "C26");
_Static_assert(C27 == 1, "C27");
