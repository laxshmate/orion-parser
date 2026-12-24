static int helper(int x) { return x; }
int q(int x) { return helper(x); }
int twice(int x) { return q(x) + q(x); }
int g = 5;
int tab[3] = {1, 2, 3};
