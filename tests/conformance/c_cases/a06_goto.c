void step(int);
int gotos(int n)
{
    int i = 0;
back:
    step(i);
    if (++i < n) goto back;
    if (n > 100) goto out;
    {
        inner: step(-1);
        if (n == 7) { n--; goto inner; }
    }
    for (;;) {
        if (i-- <= 0) goto out;
        step(i);
    }
out:
    ;
    goto end;
end:
    return i;
}
