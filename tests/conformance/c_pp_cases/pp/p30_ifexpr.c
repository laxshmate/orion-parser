#define X
#define HINC "p08_inc.h"
#define HSYS <stdio.h>
#if -1 > 0u
T0
#else
F0
#endif
#if 0x7fffffffffffffff + 1
T1
#else
F1
#endif
#if 1 << 63
T2
#else
F2
#endif
#if 1 << 64
T3
#else
F3
#endif
#if -1 >> 1
T4
#else
F4
#endif
#if 5 / -2 == -2
T5
#else
F5
#endif
#if -5 % 2 == -1
T6
#else
F6
#endif
#if (2 || 1/0)
T7
#else
F7
#endif
#if (0 && 1/0)
T8
#else
F8
#endif
#if 1 ? 2 : (1/0)
T9
#else
F9
#endif
#if (1 ? -1 : 0u) > 0
T10
#else
F10
#endif
#if (0, 1)
T11
#else
F11
#endif
#if 'ab'
T12
#else
F12
#endif
#if '\377' < 0
T13
#else
F13
#endif
#if '\x80' < 0
T14
#else
F14
#endif
#if L'\xffff'
T15
#else
F15
#endif
#if u8'a'
T16
#else
F16
#endif
#if 1u
T17
#else
F17
#endif
#if 1ul
T18
#else
F18
#endif
#if 1ll
T19
#else
F19
#endif
#if 1ULL
T20
#else
F20
#endif
#if ~0u == 0xffffffffffffffff
T21
#else
F21
#endif
#if defined X
T22
#else
F22
#endif
#if defined(X)
T23
#else
F23
#endif
#if true
T24
#else
F24
#endif
#if false
T25
#else
F25
#endif
#if -9223372036854775807 - 1 < 0
T26
#else
F26
#endif
#if 18446744073709551615 == -1
T27
#else
F27
#endif
#if 18446744073709551616
T28
#else
F28
#endif
#if 0x10000000000000000
T29
#else
F29
#endif
#if !0 + !!2
T30
#else
F30
#endif
#if (1 ? 2 : 3) ? 4 : 5
T31
#else
F31
#endif
#if 1 ? 2 : 3 ? 4 : 5
T32
#else
F32
#endif
#if -1 / 0u
T33
#else
F33
#endif
#if -1 < 0 ? 1 : 0u
T34
#else
F34
#endif
#if U'\xffffffff' > 0
T35
#else
F35
#endif
#if u'\xffff' > 0
T36
#else
F36
#endif
#if '\0' == 0
T37
#else
F37
#endif
#if '\a\b'
T38
#else
F38
#endif
#if 0b101 == 5
T39
#else
F39
#endif
#if 1 == 1L == 1
T40
#else
F40
#endif
#if +-+-1
T41
#else
F41
#endif
#if (-1) * (-1)
T42
#else
F42
#endif
#if -0x8000000000000000 / -1
T43
#else
F43
#endif
#if -9223372036854775807-1 % -1
T44
#else
F44
#endif
#if __STDC_VERSION__ >= 201710L
T45
#else
F45
#endif
#if __has_include("p08_inc.h")
T46
#else
F46
#endif
#if __has_include(<stdio.h>)
T47
#else
F47
#endif
#if __has_include(<nonexist.h>)
T48
#else
F48
#endif
#if __has_attribute(noreturn)
T49
#else
F49
#endif
#if __has_attribute(__noreturn__)
T50
#else
F50
#endif
#if __has_builtin(__builtin_expect)
T51
#else
F51
#endif
#if __has_builtin(nope)
T52
#else
F52
#endif
#if __has_c_attribute(fallthrough)
T53
#else
F53
#endif
#if __has_cpp_attribute(nodiscard)
T54
#else
F54
#endif
#if __has_include_next(<stdio.h>)
T55
#else
F55
#endif
#if UNDEF_ID
T56
#else
F56
#endif
#if UNDEF_ID + 1 == 1
T57
#else
F57
#endif
#if '\u00e9'
T58
#else
F58
#endif
#if 1 ?: 2
T59
#else
F59
#endif
#if 0x1p3
T60
#else
F60
#endif
#if 07 == 7
T61
#else
F61
#endif
#if 08
T62
#else
F62
#endif
#if 1i
T63
#else
F63
#endif
#if 1.0
T64
#else
F64
#endif
#if 1 = 1
T65
#else
F65
#endif
#if 
T66
#else
F66
#endif
#if 1 2
T67
#else
F67
#endif
#if FOO(1)
T68
#else
F68
#endif
#if defined
T69
#else
F69
#endif
#if defined(
T70
#else
F70
#endif
#if defined (X
T71
#else
F71
#endif
#if (1
T72
#else
F72
#endif
#if 1)
T73
#else
F73
#endif
#if 1 +
T74
#else
F74
#endif
#if '
T75
#else
F75
#endif
#if "s"
T76
#else
F76
#endif
#if 1 / 0
T77
#else
F77
#endif
#if 1 % 0
T78
#else
F78
#endif
#if 2 << -1
T79
#else
F79
#endif
#if 1 >> -1
T80
#else
F80
#endif
#if -1 << 1 == -2
T81
#else
F81
#endif
#if 0x7fffffffffffffff * 2
T82
#else
F82
#endif
#if -0x7fffffffffffffff - 2
T83
#else
F83
#endif
#if __has_include(HINC)
HI1
#endif
#if __has_include(HSYS)
HI2
#endif
