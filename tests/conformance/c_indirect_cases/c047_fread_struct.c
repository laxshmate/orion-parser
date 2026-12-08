// A struct read back from a file: its function member comes from outside.
#include <stdio.h>
typedef int (*fn_t)(int);
struct rec { fn_t cb; int id; };
static int f(int x) { return x + 1; }
int main(void)
{
    struct rec out = { f, 1 }, in;
    FILE *fp = tmpfile();
    int r = 0;
    if (!fp) return 0;
    fwrite(&out, sizeof out, 1, fp);
    rewind(fp);
    if (fread(&in, sizeof in, 1, fp) == 1)
        r = in.cb(1); /*@~ f */
    fclose(fp);
    return r < 0;
}
