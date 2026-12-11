enum E : short { A }; _Static_assert(_Generic((enum E)0, short: 1, default: 0), "");
