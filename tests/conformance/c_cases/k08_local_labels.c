int f(int);
int g(int x) {
  { __label__ out, again; again: if (x--) goto again; if (x) goto out; f(x); out: ; }
  { __label__ out; if (x) goto out; f(1); out: ; }
  return x;
}
