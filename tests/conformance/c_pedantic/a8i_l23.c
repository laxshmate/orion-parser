char c[] = "ÿþ";
enum { N = sizeof c };
int t[N == 3 ? 1 : -1];
