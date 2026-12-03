# KalebOS: the graphical session starts on the first console.
if [ -z "$DISPLAY" ] && [ "$(tty)" = "/dev/tty1" ]; then
  startx /usr/bin/kalebos-session -- -nolisten tcp vt1 >/tmp/kalebos-x.log 2>&1
  echo
  echo "The KalebOS session ended."
  echo "  kaleb                                  - the Kaleb language REPL"
  echo "  startx /usr/bin/kalebos-session        - start the session again"
  echo "  X log: /tmp/kalebos-x.log"
fi
[ -f ~/.bashrc ] && . ~/.bashrc
