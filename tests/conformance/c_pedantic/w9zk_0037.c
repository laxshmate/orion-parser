struct f { int n; short a[]; } *p; _Static_assert(__alignof__(p->a) == 4, "");
