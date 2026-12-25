struct f { int n; int a[]; }; struct f *p; int x __attribute__((aligned(__alignof__(p->a))));
