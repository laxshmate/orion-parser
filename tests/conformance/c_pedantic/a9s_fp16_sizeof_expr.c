__fp16 a;
_Static_assert(sizeof(a + a) == sizeof(__fp16), "");
_Static_assert(sizeof(a + 1.0f) == 4, "");
