void work(int);
int nested(int a, int b)
{
    int r = 0;
    switch (a) {
    case 0:
        switch (b) {
        case 1: r++;
        case 2: { r += 2; break; }
        default: work(b);
        }
    case 1:
        for (int i = 0; i < 3; i++) {
            if (i == 1) continue;
            work(i);
        }
        break;
    default:
        while (r < 10) { r++; if (r == 5) break; }
        /* fallthrough */
    case 3:
        do { r--; } while (r > 0);
        {
            case 4: r = 4;
        }
        if (b) { case 5: r = 5; }
    }
    return r;
}

void duff(char *to, const char *from, int count)
{
    int n = (count + 7) / 8;
    switch (count % 8) {
    case 0: do { *to++ = *from++;
    case 7:      *to++ = *from++;
    case 6:      *to++ = *from++;
    case 5:      *to++ = *from++;
    case 4:      *to++ = *from++;
    case 3:      *to++ = *from++;
    case 2:      *to++ = *from++;
    case 1:      *to++ = *from++;
            } while (--n > 0);
    }
}

int empty_switch(int x) { switch (x) ; switch (x) default: ; switch (x) case 1: return 1; return 0; }
