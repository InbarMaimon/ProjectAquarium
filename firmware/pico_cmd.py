import time

CTRL_C_STR = "\x03"

def run(repl, cmd):
    repl.write(CTRL_C_STR.encode())     # Clear any partial line
    if type(cmd) is str:
        repl.write((cmd + '\r\n').encode())
    elif type(cmd) is list:
        for cmd_line in cmd:
            repl.write((cmd_line + '\r\n').encode())
    time.sleep(0.1)
    return