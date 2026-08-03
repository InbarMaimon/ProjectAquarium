import sys
import select

def run(handle_line, banner=None):
    if banner is not None:
        for ln in (banner if isinstance(banner, (list, tuple)) else [banner]):
            print(ln)
    buf = ""
    while True:
        # Poll stdin without blocking (works on Pico USB serial)
        if sys.stdin in select.select([sys.stdin], [], [], 0)[0]:
            ch = sys.stdin.read(1)
            if ch in ("\r", "\n"):
                if buf:
                    sys.stdout.write("\n> ")
                    try:
                        handle_line(buf)
                    except Exception as e:
                        sys.stdout.write(f"err: {e}\n")
                    buf = ""
                else:
                    continue
            elif ch in ("\x08", "\x7f"):   # backspace
                if buf:
                    buf = buf[:-1]
                    sys.stdout.write("\x08 \x08")
            elif ch == "\x1b":
                continue
            else:
                buf += ch
                sys.stdout.write(ch)