struct k { struct q (*f)(void); } *kp; void h(void) { kp->f(); }
