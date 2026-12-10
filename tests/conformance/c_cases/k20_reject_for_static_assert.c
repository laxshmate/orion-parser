int f(int x) {
  for (_Static_assert(1, "for"); x > 0; x--) {}
  return x;
}
