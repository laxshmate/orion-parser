unsigned __int128 a;
void f(void) { __atomic_fetch_add(&a, 1, 0); __sync_fetch_and_add(&a, 1); }
