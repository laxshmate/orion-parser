// CLANG-FLAGS: -fgnu-keywords
enum E { E0, E1 };
char c; unsigned char uc; short s; unsigned short us; int i; unsigned u; long l; long long ll;
unsigned long long ull; _Bool b; enum E e; char *pc; void *pv; int (*fp)(void); volatile int vi; __int128 q;
struct S { int m; } st;
int f(void) {
  long r = 0;
  r += __sync_fetch_and_add(&c, 1) + __sync_fetch_and_sub(&uc, 1) + __sync_fetch_and_or(&s, 1)
     + __sync_fetch_and_and(&us, 1) + __sync_fetch_and_xor(&i, 1) + __sync_fetch_and_nand(&u, 1);
  r += __sync_add_and_fetch(&l, 1) + __sync_sub_and_fetch(&ll, 1) + __sync_or_and_fetch(&ull, 1)
     + __sync_and_and_fetch(&b, 1) + __sync_xor_and_fetch(&e, 1) + __sync_nand_and_fetch(&vi, 1);
  r += __sync_val_compare_and_swap(&i, 1, 2) + __sync_bool_compare_and_swap(&ll, 1, 2)
     + (long)__sync_lock_test_and_set(&pc, 0) + (long)__sync_swap(&pv, 0);
  __sync_lock_release(&s);
  __sync_lock_release_4(&c);
  r += __sync_fetch_and_add_1(&l, 1) + __sync_fetch_and_add_16(&s, 1) + __sync_val_compare_and_swap_2(&i, 1, 2);
  r += (long)__sync_fetch_and_add(&q, 1) + (long)__sync_swap(&fp, 0) + __sync_fetch_and_add(&st.m, 1);
  r += __sync_fetch_and_max(&i, 1) + __sync_fetch_and_umin(&u, 1);
  __sync_synchronize();
  return (int)r;
}
