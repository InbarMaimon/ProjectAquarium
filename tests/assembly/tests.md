### Preliminary checks:
- what do I press for a run to begin?
  - there is one Jupyter cell that handles each run. Process is determined by a script file.
- what is the output format? how to determine?
  - the output is pure binary, convertible to python floats via

        ```
        RES_BN = cfg.cdc.RES_SIZE   # number of bytes per result
        raw = np.fromfile(listener.dpath, dtype=np.uint8)
        data = raw[:raw.size // RES_BN * RES_BN].view(cfg.cdc.NP_FMT)
        ```

- what is the full range of the calibration screw of the capacitive height sensor (CHS)?
  - 1cm
 
### Bringup protocol:
- Connect computer to pico.
- Connect commander and print "ready"
- run 10 sec. CDC measurement
- 




### Test 2: monochromatic input
- run a monochromatic input.
- take a video of the system.
- observe vibrations
- ...