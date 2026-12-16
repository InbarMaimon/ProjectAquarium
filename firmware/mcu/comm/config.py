TXBUF_DEFAULT = 8204
_NAME = "txbuf.cfg"

try:                        # If run on host, get full path:
    try:
        _DIR = __file__.rsplit("/", 1)[0]       # host: absolute; device: "comm"
    except NameError:
        _DIR = "comm"
    TXBUF_PATH = _DIR + "/" + _NAME
except (NameError, AttributeError):
    TXBUF_PATH = _NAME      # device: no __file__, cwd is the root

def get_txbuf():
    try:
        with open(TXBUF_PATH) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        print(f"Reading from file failed. Defaulted to {TXBUF_DEFAULT}.")
        return TXBUF_DEFAULT