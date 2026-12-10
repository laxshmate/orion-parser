#define MY_INFINITY (1.0 / 0)
static const double inf = MY_INFINITY;
double neg = -1.0 / 0;
int pos = 1.0 / 0 > 0;
double get(void) { return inf + neg + pos; }
