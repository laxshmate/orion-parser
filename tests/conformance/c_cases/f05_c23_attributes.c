/* audit6 R7: C23 attributes in C17 (Clang takes them as an extension in GNU mode): the same graph as without them,
   their names kept like those of __attribute__ */
[[deprecated("use new_api")]] int old_api(int x);
[[noreturn]] void die(int code);
[[gnu::unused]] static int counter [[maybe_unused]] = 0;
struct [[deprecated]] point { int x [[deprecated]]; [[maybe_unused]] int y; };
enum [[deprecated]] color { RED [[deprecated]], GREEN [[maybe_unused]] = 2, BLUE };
int old_api(int x) { return x + 1; }
int classify([[maybe_unused]] int c, int d [[maybe_unused]])
{
    [[maybe_unused]] int scratch = 0;
    int r = 0;
    switch (c) {
    case 0:
        r += old_api(d);
        [[fallthrough]];
    case 1:
        r += 2;
        if (r > 3) {
            r--;
            [[gnu::fallthrough]];
        }
    case 2:
        r += GREEN;
        break;
    default:
        die(r);
    }
    [[maybe_unused]] done:
    return r;
}
