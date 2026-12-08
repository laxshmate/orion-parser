// Even and odd through a pointer each.
typedef int (*pred_t)(unsigned);
static pred_t other_even, other_odd;
static int is_even(unsigned n) { return n == 0 ? 1 : other_odd(n - 1); /*@ is_odd */ }
static int is_odd(unsigned n) { return n == 0 ? 0 : other_even(n - 1); /*@ is_even */ }
int main(void)
{
    other_even = is_even;
    other_odd = is_odd;
    return is_even(6) == 1 ? 0 : 1;
}
