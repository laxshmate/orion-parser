int w[][4] = { L"ab", L"cd" };
enum { A = sizeof w, B = sizeof((int[][3]){ L"ab", L"c", L"" }) };
