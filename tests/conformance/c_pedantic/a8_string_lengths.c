_Static_assert(sizeof("a" U"bc") == 16, "");
_Static_assert(sizeof(u"\U0001F600") == 6, "");
_Static_assert(sizeof("\U0001F600") == 5, "");
_Static_assert(sizeof(u"\xffff\U00010000") == 8, "");
_Static_assert(_Generic("a" u"b", unsigned short *: 1, default: 0), "");
