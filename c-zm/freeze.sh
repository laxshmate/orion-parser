#!/bin/bash
# freeze.sh: mp10/frz = the committed tree; mat/ck9h points at it; earlier final results removed
cd /home/user/a9zl/mp10; F=$PWD/frz; rm -rf $F final fin mat/ck9h /opt/orion-env/log/zm/{chain,att,re,final.log} pyfin.log*; mkdir -p $F mat/ck9h
git -C /home/user/wt/zm archive HEAD | tar x -C $F; ln -s /home/user/wt/zm/.venv $F/.venv; git -C /home/user/wt/zm rev-parse HEAD > $F/COMMIT
cp -r ../ck9h/h mat/ck9h/; grep -rl "wt/zl" mat/ck9h/h | grep "\.py$\|\.sh$" | xargs sed -i "s#/home/user/wt/zl#$F#g; s#/home/user/a9zl/ck9h/h#/home/user/a9zl/mp10/mat/ck9h/h#g"
