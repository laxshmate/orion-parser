int f(int);
int g(int x) {
  if (x) goto out;
  f(1);
  switch (x) { case 1: f(2); case 2: }
  switch (x) { default: }
  { inner: }
out:
}
int h(int x) { while (x--) { f(x); next: } return x; }
