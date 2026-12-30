"""disag.py TXT OUT -> stdout: the texts of TXT that OUT (zq.py's long form) lists as disagreeing"""
import sys
S=[l.rstrip("\n") for l in open(sys.argv[1]) if l.strip()]
T={l.rstrip()[-150:].strip() for l in open(sys.argv[2]) if l.startswith("X  ")}
for s in S:
    if s[-150:].strip() in T or any(len(t)<150 and s.endswith(t) for t in ()): print(s)
