// Nodes from malloc, each with its function.
#include <stdlib.h>
typedef int (*fn_t)(int);
struct node { fn_t f; struct node *next; };
static int a(int x) { return x + 1; }
static int b(int x) { return x + 2; }
static struct node *push(struct node *head, fn_t f)
{
    struct node *n = malloc(sizeof *n);
    n->f = f;
    n->next = head;
    return n;
}
int main(void)
{
    struct node *head = push(push(0, a), b);
    struct node *n;
    int r = 0;
    for (n = head; n; n = n->next)
        r += n->f(r); /*@ a b */
    while (head) { n = head->next; free(head); head = n; }
    return r < 0;
}
