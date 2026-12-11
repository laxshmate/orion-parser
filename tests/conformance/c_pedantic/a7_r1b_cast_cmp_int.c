int g[4];
enum { X = (int *)((char *)&g[0] + 4) == &g[1] };
