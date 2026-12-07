main(argc, argv) char **argv; { return argc + sub(argv[0][0]); }
sub(c) { if (c) return 1; while (c) c--; return c; }
