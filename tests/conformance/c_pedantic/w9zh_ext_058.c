char s[][3] = { __extension__ "ab", { __extension__ "cd" }, [2] = __extension__ "ef" }; int k[sizeof s == 9 ? 1 : -1];
