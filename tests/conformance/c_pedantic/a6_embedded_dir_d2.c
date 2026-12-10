#define X(a) a
int b = X(
  #  ifdef Q
1
  #else
2
#endif
);
