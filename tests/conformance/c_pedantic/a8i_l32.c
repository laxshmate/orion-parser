enum { N = sizeof("é" "Ã©") };
int t[N == 4 ? 1 : -1];
