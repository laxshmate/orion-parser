enum {
  S1 = __builtin_strlen("hello"), S2 = __builtin_strlen("ab\0cd"), S3 = __builtin_strlen("" "x" "yz"),
  S4 = __builtin_strlen("hello" + 2), S5 = __builtin_strcmp("abc", "abd"), S6 = __builtin_strcmp("b", "a"),
  S7 = __builtin_strcmp("x", "x"), S8 = __builtin_strncmp("abcx", "abcy", 3), S9 = __builtin_memcmp("ab", "ac", 2),
  S10 = __builtin_memcmp("ab", "ac", 1), S11 = __builtin_wcslen(L"wide"), S12 = __builtin_wcscmp(L"a", L"b"),
  S14 = __builtin_strchr("hello", 'z') == 0,
  S15 = __builtin_strcmp("\xff", "a")
};
