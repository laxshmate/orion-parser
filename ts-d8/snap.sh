# snap.sh DIR : the current src and tools
d=/home/user/tsd8-work/$1; rm -rf $d; mkdir -p $d/tools; cp -r /home/user/wt/tsd8/src $d/; (cd /home/user/wt/tsd8/tools && tar cf - --exclude node_modules conformance | tar xf - -C $d/tools)
cd $d/src; find . -name "*.pyc" -delete; find . -name "*.py" | sort | xargs sha1sum | sha1sum
