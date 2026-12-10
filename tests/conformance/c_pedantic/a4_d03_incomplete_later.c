struct later;
struct later *mk(void);
extern int arr[];
int first(void) { return arr[0]; }
struct later { int x; };
int arr[10] = { 5 };
int use(struct later *l) { return l->x + (int)sizeof(struct later) + (int)sizeof arr; }
union u;
union u *up;
union u { int i; float f; };
enum e;
