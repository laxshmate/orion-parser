struct k { struct q (*f)(void); } *kp; void h(void) { (void)kp->f(); }
