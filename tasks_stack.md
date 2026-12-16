### Power supply purchase:
- Experiment with higher currents and if possible, with AC riding on the DC, to see if it harms the anodization process.

### Others:
- Document use of stubs.
- Document in the README the ports - setting and meaning.
- Document the choice of external resistor and generally choices of config.
- Document wiring.

### Current priority:
1. Sensitivity test for the CDC.
2. Anodization:
   1. Procedure
   2. Run
   3. Buy power source
3. Pico:
   1. Implement the basic structure of the ruling code:
      1. host -> core 0
      2. core 0 -> host, two channels
      3. core 0 -> CDC
      4. CDC -> core 0
      5. core 0 -> core 1
      6. core 1 -> core 0
      7. core 1 -> driver
   2. As tasks:
         1. Commander - implemented.
         2. Listener
         3. Test cooperation.
         4. Extract slow tests and probes from firmware to aquarium, implemented with Commander and Listener.
         5. Get a time series of a reading, analyse for stability at stillness.
4. CDC:
   1. Do we need compensation?
   

### Lower priority
We want to estimate the physical parameters of the capillary waves we set to observe.
For this we need to know:
1. Their height spectrum - the expected amplitude as a function of wavenumber/frequency.
2. In particular, if and where there's a high cutoff.
Next, we want to understand the theoretical dispersion, so we need to:
1. Implement the code for a fitting model.
2. Estimate the parameter values (complex elasticity etc.) for various conditions: compile a small library of parameters by surfactant type.
3. Plot the contribution of various components, if extractable, against wavenumber/frequency.
