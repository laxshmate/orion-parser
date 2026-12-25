struct f { int n; int a[]; } *p; _Static_assert(__alignof__(p->a) == 4, "");
