struct __attribute__((packed)) q *p; struct q { char c; int a; }; _Static_assert(sizeof(struct q) == 5, "");
