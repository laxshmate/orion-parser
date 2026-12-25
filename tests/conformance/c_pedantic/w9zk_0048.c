int (*pf)(void); _Static_assert(__alignof__(*pf) == 4, "");
