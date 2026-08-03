import numpy as np
import matplotlib.pyplot as plt

R   = 2.5       # Ohm
L   = 0.6e-3    # H
f0  = 20e3      # Hz
r   = 0.05      # %
V0  = 24.0        # V

T   = 1.0 / f0 
tau = L / R
a   = R / L


def current_fourier(t, K=2000):
    """Periodic steady-state current via Fourier series (K harmonics each side)."""
    I = np.full_like(t, V0 * r / R, dtype=complex)      # k = 0 term
    k = np.arange(1, K + 1)
    c = (1.0 - np.exp(-2j * np.pi * k * r)) / (2j * np.pi * k)   # V_k / V0
    H = 1.0 / (R + 2j * np.pi * k * f0 * L)
    A = V0 * c * H                                       # complex amplitude, k > 0
    ph = np.exp(2j * np.pi * f0 * np.outer(t, k))
    I += (A * ph).sum(1) + np.conj(A * ph).sum(1)        # k < 0 is the conjugate
    return I.real

def current_exact(t):
    """Closed-form periodic steady state: exponential charge/discharge segments."""
    A = np.exp(a * T)
    B = np.exp(a * r*T)
    Y = (A - B)/(A - 1)

    s = np.mod(t, T)
    on = s < r * T
    return V0/R * np.where(on,
                    1 - Y * np.exp(-a*s),
                    (1 - Y / B) * np.exp(-a*(s - r*T)))


t = np.linspace(0, 3 * T, 3000)
If, Ie = current_fourier(t), current_exact(t)
print(f"max |Fourier - exact| = {np.abs(If - Ie).max():.3e} A "
      f"(peak current {Ie.max():.3f} A)")

fig, ax = plt.subplots(2, 1, sharex=True, figsize=(9, 6))
ax[0].plot(t * 1e3, V0 * (np.mod(t, T) < r * T), lw=1)
ax[0].set_ylabel("V [V]")
ax[1].plot(t * 1e3, Ie, label="exact")
ax[1].plot(t * 1e3, If, "--", label="Fourier")
ax[1].set_xlabel("t [ms]"); ax[1].set_ylabel("I [A]"); ax[1].legend()
plt.tight_layout()
plt.show()
# plt.savefig("/mnt/user-data/outputs/rl_pwm.png", dpi=130)
