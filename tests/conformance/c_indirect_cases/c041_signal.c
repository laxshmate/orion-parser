// signal and raise: the library calls the handler.
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
typedef void (*handler_t)(int);
static volatile int seen;
static void on_usr1(int s) { seen += s; }
int main(void)
{
    handler_t h = on_usr1;
    signal(SIGUSR1, h);
    raise(SIGUSR1);
    h(1); /*@ on_usr1 */
    return seen < 0;
}
