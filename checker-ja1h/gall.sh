. /home/user/ckja1h/new8/lib.sh; M=/home/user/ja1h-work
for k in 311 312 313 314 315 316 317 318 411 412 413 414; do A="$A $M/reg/gen24_$k.json=$M/out/gen24_$k.b"; F="$F $M/out/gen24_$k.b"; done
LIM=16 python ground2.py out/g2_m24.txt $A; python shown.py out/g2_m24.txt $F
