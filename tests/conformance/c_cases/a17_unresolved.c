struct Unknown;
typedef struct Opaque Opaque;
int known(int);
void (*gp)(void);
int unres(Opaque *o, struct Unknown *u, int (*cb)(int))
{
    void (*lp)(void);
    gp();
    cb(1);
    (void)o; (void)u;
    lp = 0;
    lp();
    return known(2);
}
