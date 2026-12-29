struct k { int w : 3; } ks; int y; int g1(int); __typeof__(_Generic(g1("a"), int: ks.w)) x;
