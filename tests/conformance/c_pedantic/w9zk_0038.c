struct f { char n; char a[]; } *p; _Static_assert(__alignof__(p->a) == 1, "");
