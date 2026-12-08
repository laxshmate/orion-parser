// The previous handler comes back from the library.
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
typedef void (*handler_t)(int);
static int seen;
static void h1(int s) { seen += 1; }
static void h2(int s) { seen += 2; }
int main(void)
{
    handler_t old;
    signal(SIGUSR1, h1);
    old = signal(SIGUSR1, h2);
    old(1); /*@~ */
    return seen < 0;
}
