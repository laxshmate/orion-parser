int g(int x) {
#pragma clang diagnostic error "-Wdivision-by-zero"
  return x / 0;
}
