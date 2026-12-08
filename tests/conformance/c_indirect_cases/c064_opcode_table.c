// An interpreter loop with a table of opcodes.
typedef struct vm { int acc; int pc; } vm_t;
typedef void (*op_t)(vm_t *);
static void op_inc(vm_t *m) { m->acc++; }
static void op_dbl(vm_t *m) { m->acc *= 2; }
static void op_halt(vm_t *m) { m->pc = -1; }
static const op_t ops[] = { op_inc, op_dbl, op_halt };
static const int prog[] = { 0, 1, 0, 2 };
int main(void)
{
    vm_t m = { 0, 0 };
    while (m.pc >= 0)
        ops[prog[m.pc++]](&m); /*@ op_inc op_dbl op_halt */
    return m.acc < 0;
}
