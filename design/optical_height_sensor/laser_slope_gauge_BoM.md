# Laser slope gauge and plunger wave generator — Bill of Materials

Tank: 60 × 30 × 40 cm glass, water 20 cm deep. Laser gauge at x = 12 cm, z = 15 cm (refraction: laser above, detector below the tank floor). Plunger axis at x = 5.5 cm, z = 15 cm.

Prices are approximate snapshots (aggregators, quotes, purchase records) and are not confirmed current. "—" means generic, owned, or workshop-made.

---

## 1. Essentials (buy)

### 1.1 Laser

| # | Item | Part | Qty | Approx. price |
|---|---|---|---|---|
| E1 | 520 nm laser module, < 0.39 mW, Class 1, 3–6 VDC | Quarton VLM-520-60 LPO | 1 | ~$49 |
| E2 | Focusing lens, Ø1", f = 150 mm, AR 350–700 nm | Thorlabs LA1433-A | 1 | ~€29 |

Power: Pico A VBUS (5 V) and GND.

### 1.2 Detector optics

| # | Item | Part | Qty | Approx. price |
|---|---|---|---|---|
| E3 | Collecting lens, Ø1", f = 75 mm, AR 350–700 nm, convex side up | Thorlabs LA1608-A | 1 | ~€29 (estimate) |

No ND filter needed: the S5991-01 saturates at 500 µA; expected photocurrent is 30–110 µA.

### 1.3 PSD board (Ø25.3 mm, see `psd_tia_v1_gerbers.zip`)

| Ref | Item | Value / part | Qty | Approx. price |
|---|---|---|---|---|
| U1 | 2D tetra-lateral PSD, 9 × 9 mm, top side | Hamamatsu S5991-01 | 1 | £87 |
| U2 | Quad op-amp, rail-to-rail, SOIC-14, bottom side | MCP6004-I/SL | 1 | ~$1 (not verified) |
| RfA–RfD | Feedback resistor, 0805 thin film | 10 kΩ, 0.1 %, ≤ 25 ppm/K | 4 | — |
| CfA–CfD | Feedback capacitor, 0805 | 39 nF C0G (≈400 Hz bandwidth) | 4 | — |
| RsA–RsD | Output resistor, 0603 | 100 Ω | 4 | — |
| R1, R2 | Vref divider, 0603 | 10 kΩ, 1 % | 2 | — |
| C1 | Vref capacitor, 0805 | 10 µF X7R | 1 | — |
| C3 | Op-amp decoupling, 0603 | 100 nF X7R | 1 | — |
| C4 | Cathode decoupling, 0603, top side | 100 nF X7R | 1 | — |
| R3 | Supply filter, 0603 | 10 Ω | 1 | — |
| C5 | Supply filter, 1206 | 47 µF ceramic | 1 | — |
| J1 | Cable pads (3V3, GND, X1, X2, Y1, Y2, VR) | 7 SMD pads | — | — |
| PCB | 2-layer FR4 1.6 mm, Ø25.3 mm, 0.3/0.6 mm vias | hobby fab, small batch | 1 | $5–20 |

Supply: 3.3 V from Pico A 3V3_OUT. Vref = 1.65 V, outputs 0.65–1.65 V.

Verify before ordering: S5991-01 pin numbering (assumed X1, nc, nc, nc, Y1, X2, nc, K, nc, Y2 counter-clockwise from the index mark) and the footprints.

### 1.4 Acquisition

| # | Item | Part | Qty | Approx. price |
|---|---|---|---|---|
| E4 | Microcontroller with ADC | Raspberry Pi Pico 2 | 2 | owned |
| E5 | Shielded 7-conductor cable, PSD board to Picos | generic | ~1 m | — |
| E6 | Hookup wire: joined ADC_VREF (pin 35), trigger (GP15 → GP15), common GND, laser leads | generic | — | — |
| E7 | USB cables to laptop | — | 2 | owned |

Channel map: Pico A GP26/27/28 = X1, X2, Y1; Pico B GP26/27 = Y2, Vref. Sampling 20 kS/s per channel, bursts triggered by Pico A.

---

## 2. Mounting (workshop or Thorlabs)

| # | Item | Thorlabs option | Workshop spec |
|---|---|---|---|
| M1 | Laser-head tube | AD10F (~$34) + SM1L30 (~$29) | Ø30.5 mm outside; Ø10 mm module bore with set screw; Ø25.4 mm lens seat at the lower end; lens flat face 14.75 cm above still water |
| M2 | Detector tube | SM1L40 (~$50) | ≈ 91 mm long, Ø30.5 mm outside; Ø25.4 mm seats for the lens (top) and PSD board ≈ 72 mm below the lens flat face, adjustable ±3 mm |
| M3 | Retaining rings | SM1RR × 4 (2 come with the tubes) | two per seat: laser lens, collecting lens, PSD board |
| M4 | Laser bridge | — | Al bar 4 × 1.5 × 35 cm across the rims at x = 12 cm; Ø30.5 mm bore at z = 15 cm; nylon-tip set screw |
| M5 | Riser plate | — | ≥ 62 × 32 cm, 1.2 cm, rigid; Ø30.5 mm bore at x = 12, z = 15 cm; set screw |
| M6 | Riser legs | — | 4 × 18 cm |
| M7 | Foam mat under the tank | — | 3 mm, with a hole matching the bore |

---

## 3. Plunger wave generator (alternative to the vent)

| # | Item | Spec | Qty | Source |
|---|---|---|---|---|
| P1 | Voice-coil motor | Moticont GVCM-051-025-01 (Ø50.8 × 25.4 mm, 12.7 mm stroke, 23.5 N continuous) | 1 | owned |
| P2 | Plunger bridge | Al bar 8 × 1.5 × 35 cm across the rims at x = 1.5–9.5 cm; clearance hole for the motor shaft | 1 | workshop |
| P3 | Hanger posts | Ø6 mm, bridge to lower plate, at (x ± 3.3, z ± 3.3) cm around the axis | 4 | workshop |
| P4 | Upper plate | 8 × 8 × 0.6 cm Al, magnet housing screwed to its underside; shaft clearance hole | 1 | workshop |
| P5 | Lower plate | 8 × 8 × 0.6 cm Al, Ø16 mm central hole for the stem | 1 | workshop |
| P6 | Support spring | compression spring, ≈ Ø20 mm, between lower plate and electronics box. For a stiffness-controlled drive (f₀ ≳ 60 Hz): k ≈ 40 N/mm, sag ≈ 0.07 mm. Choose k with the model's spring slider once the coil-assembly mass is weighed. | 1 | catalogue |
| P7 | Stem | Ø10 mm PVC, electronics box to upper paddle bar, through the lower plate | 1 | workshop |
| P8 | Upper paddle bar | 3 × 1 × 28 cm PVC, screwed to the stem | 1 | workshop |
| P9 | Wedge | right-triangle bar, 15 × 15 mm cross-section, 28 cm long; vertical face toward the vent, sloped face toward the tank centre; 7.5 mm immersed at rest | 1 | workshop |
| P10 | Bracing rods | Ø5 mm PVC; at z = 2.5, 10, 20, 27.5 cm: one vertical plus one diagonal from a shared node on the wedge | 8 | workshop |
| P11 | Motor driver | amplifier for the sine drive, ≥ 23.5 N continuous at the motor's coil rating | 1 | not specified |

Moving mass ≈ 277 g (PVC parts ≈ 177 g + coil assembly assumed 100 g, not verified).

---

## 4. Removed during design

NE05A ND filter, DS5 supply, MCP3208 ADC, LM4040 reference, PDP90A PSD, KPA101 controller, TPS002 supply, C2 (100 nF on Vref).
