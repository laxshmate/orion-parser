void *vp; int a[sizeof(&*vp)] __attribute__((aligned(sizeof(&*vp))));
