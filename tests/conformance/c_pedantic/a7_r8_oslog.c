enum { L0 = __builtin_os_log_format_buffer_size(""), L1 = __builtin_os_log_format_buffer_size("%d", 1),
       L2 = __builtin_os_log_format_buffer_size("%d %ld", 1, 2L), L3 = __builtin_os_log_format_buffer_size("%s", "a"),
       L4 = __builtin_os_log_format_buffer_size("%p %c", (void *)0, 'a'), L5 = __builtin_os_log_format_buffer_size("x%%y") };
