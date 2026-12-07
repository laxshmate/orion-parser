/* '$' in identifiers (GNU -fdollars-in-identifiers, on by default in GCC and Clang):
   object, macro, function-like macro, function, parameter, struct tag and member,
   typedef, enumerator and label names. */
#define LIMIT$ 3
#define TWICE$(v$) ((v$) * 2)
#define CALL$(f$, a$) f$(a$)

struct pair$ { int $first; int sec$ond; };
typedef struct pair$ pair$t;
enum mode$ { MODE$A, MODE$B = LIMIT$ };

static int $count;

static int step$(int $n)
{
    return $n + 1;
}

int sum$(pair$t *p$)
{
    int total$ = p$->$first + p$->sec$ond;
    if (total$ > LIMIT$)
        total$ = step$(total$);
    for (int i$ = 0; i$ < LIMIT$; i$++)
        $count += TWICE$(i$);
    switch ($count) {
    case MODE$A:
        goto done$;
    case MODE$B:
        $count = CALL$(step$, $count);
        break;
    default:
        break;
    }
done$:
    return total$ + $count;
}

int main(void)
{
    pair$t v$ = { 1, 2 };
    struct pair$ *$p = &v$;
    return sum$($p) + step$($p->$first);
}
