enum B : _Bool { BF, BT };
_Static_assert((enum B)5 == 1, "");
_Static_assert(BT == 1, "");
