enum { L1 = __builtin_os_log_format_buffer_size("%*d %.*s", 3, 4, 5, "ab"), L2 = __builtin_os_log_format_buffer_size("%.4s %m", "abcd"),
       L3 = __builtin_os_log_format_buffer_size("%{public}s %{private}d", "a", 2), L4 = __builtin_os_log_format_buffer_size("%c %hhd %f", 'a', (char)1, 1.0f),
       L5 = __builtin_os_log_format_buffer_size("%{public, mask.abc}d", 1), L6 = __builtin_os_log_format_buffer_size("%lld %.*P", 1LL, 4, (void *)0),
       L7 = __builtin_os_log_format_buffer_size("%2$d %1$ld", 1L, 2) };
