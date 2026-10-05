TXBUF_DEFAULT = 8204
_NAME = "txbuf.cfg"

try:                        # If run on host, get full path:
    import os
    TXBUF_PATH = os.path.join(os.path.dirname(__file__),_NAME)
except (NameError, AttributeError):
    TXBUF_PATH = _NAME      # device: no __file__, cwd is the root

def get_txbuf():
    try:
        with open(TXBUF_PATH) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        print(f"Reading from file failed. Defaulted to {TXBUF_DEFAULT}.")
        return TXBUF_DEFAULT