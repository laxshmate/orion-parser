int counter;
long big;
int f(void) {
  int old = __sync_fetch_and_add(&counter, 1);
  long l = __sync_add_and_fetch(&big, 2);
  int ok = __sync_bool_compare_and_swap(&counter, 2, 3);
  short sh = 0;
  short v = __sync_val_compare_and_swap(&sh, 0, 1);
  __sync_lock_release(&counter);
  return old + (int)l + ok + v + __sync_lock_test_and_set(&counter, 5);
}
