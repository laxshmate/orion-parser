/* columns after non-ASCII text (Clang counts bytes, Orion characters: the oracles convert, spec §12.3) */
#define TWICE(v) ((v) + (v))
int g(int);
struct Größe { int wert; };
int unicode(int x) {
    int café = 1, café_2 = 2;              /* ä ö ü ß 漢字 */
    const char *s = "äöü 漢字"; int n = g(x);
    /* ää */ __asm__("ä %0 漢" : "+r"(x) : "r"(café));
    const char *t = "ää"; __asm__("" : "+r"(x) : "r"(t)); x = g(x) + café;
    struct Größe w = { .wert = 3 };
    int k = /* ✓ */ TWICE(café) + w.wert + café_2;
    if (s[0] == 'a') return g(n) + k; /* 終 */
    return /* ää */ g(x) + café;
}
