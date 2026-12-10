int f(void) {
  int x __attribute__((cleanup(release))) = 0;
  return x;
}
void release(int *p) { (void)p; }
