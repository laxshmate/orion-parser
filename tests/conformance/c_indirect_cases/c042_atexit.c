// atexit takes the function; it is called at exit from the library.
#include <stdlib.h>
static int flag;
static void bye(void) { flag++; }
static void (*saved)(void);
int main(void)
{
    saved = bye;
    atexit(bye);
    saved(); /*@ bye */
    return flag < 0;
}
