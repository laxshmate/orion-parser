#define P _Pragma("clang diagnostic error \"-Wdivision-by-zero\"")
int g(int x) { P return x / 0; }
