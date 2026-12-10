static inline int max2(int a, int b) { return a > b ? a : b; }
inline static int min2(int a, int b) { return a < b ? a : b; }
inline int clamp(int v, int lo, int hi);
inline int clamp(int v, int lo, int hi) { return max2(lo, min2(v, hi)); }
extern int clamp(int, int, int);
int main(void) { return clamp(5, 0, 3); }
