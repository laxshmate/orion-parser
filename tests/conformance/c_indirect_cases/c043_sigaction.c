// A struct handed to sigaction exposes its members.
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
#include <string.h>
static volatile int seen;
static void on_usr2(int s) { seen += s; }
int main(void)
{
    struct sigaction sa;
    void (*h)(int);
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_usr2;
    sigaction(SIGUSR2, &sa, 0);
    raise(SIGUSR2);
    h = sa.sa_handler;
    h(1); /*@~ on_usr2 */
    return seen < 0;
}
