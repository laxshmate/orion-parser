enum { A = sizeof((int[]){ L"ab" }), B = sizeof((unsigned short[]){ u"abc" }), C = sizeof((unsigned int[]){ U"abcd" }),
       D = sizeof((int[]){ L"x" "yz" }), E = sizeof((char[]){ u8"ab" }) };
