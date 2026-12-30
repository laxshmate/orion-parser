# gen.sh GEN SEED N : ck/GEN.py -> fix -> b/GEN_SEED.b
. /home/user/ja1i-work/env.sh; cd $G; python ck/$1.py $2 $3 tmp/$1_$2.raw && worp fix tmp/$1_$2.raw b/$1_$2.b 2>&1 | cut -c1-600; rm -f tmp/$1_$2.raw; grep -c $'\x01' b/$1_$2.b
