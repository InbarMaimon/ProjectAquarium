try:
    from comm import link
    link.setup()
except Exception as e:
    raise Exception("boot: USB data interface failed:", e)