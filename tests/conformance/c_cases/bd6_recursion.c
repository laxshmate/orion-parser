/* recursion shapes for the call tree's edge weights (check_c_calls): a call on a cycle is met by the walk to the
   callees and by the walk to the callers, and counts once */
int helper(void) { return 1; }
int self_rec(int n) { return n ? self_rec(n - 1) + helper() : 0; }
int pong(int n);
int ping(int n) { return pong(n); }
int pong(int n) { return ping(n); }
int t2(int n);
int t3(int n);
int t1(int n) { return t2(n); }
int t2(int n) { return t3(n); }
int t3(int n) { return t1(n); }
int twice(int n) { return n ? twice(n - 1) + twice(n - 2) + helper() + helper() : 0; }
