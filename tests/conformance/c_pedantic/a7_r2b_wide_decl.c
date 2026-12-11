int w[] = { L"ab" };
unsigned short u[] = { u"abc" };
unsigned int U[] = { U"abcd" };
unsigned short u2[] = u"ab";
int w2[] = L"abcde";
enum { A = sizeof w, B = sizeof u, C = sizeof U, D = sizeof u2, E = sizeof w2 };
