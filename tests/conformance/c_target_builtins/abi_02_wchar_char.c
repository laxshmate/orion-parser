/* audit8 R22(b): plain char and wchar_t are unsigned on ARM and AArch64; string literal lengths */
#define T(x) _Generic((x), int: 1, unsigned: 2, default: 9)
_Static_assert(T(L'a') == 2 && T(L"x"[0]) == 2 && sizeof(L'a') == 4, "wchar_t is unsigned int");
_Static_assert(L'\xffffffff' > 0 && L'\xffffffff' == 4294967295u, "wide constant value");
_Static_assert((char)-1 > 0 && (char)'\x80' == 128, "plain char unsigned");
_Static_assert(sizeof(L"ab") == 12 && sizeof("a" U"bc") == 16 && sizeof(u"\U0001F600") == 6, "string lengths");
_Static_assert(sizeof("\U0001F600") == 5 && sizeof(u8"\u00e9") == 3, "UTF-8");
