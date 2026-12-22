"""Smallest script that shows the crash: ToolkitPy 7.11.0, 32-bit Python 3.7, Reference 600.
The cell is never switched on. Close Gamry Framework first."""
import faulthandler
import toolkitpy as tkp

faulthandler.enable()

tkp.toolkitpy_init("sampling-mode-test")
pstat = tkp.Pstat("PSTAT")
pstat.set_ctrl_mode(tkp.PSTATMODE)

# 0 -> 0.1 -> -0.02 -> 0 V at 1 mV/s, one point per 10 s (10 mV steps), 1 cycle
signal = pstat.signal_r_up_dn_new([0.0, 0.1, -0.02, 0.0], [0.001] * 3, [0.0] * 3,
                                  10.0, 1, tkp.PSTATMODE)
pstat.set_signal_r_up_dn(signal)
print("signal made and set:", type(signal), flush=True)

tkp.signal_set_sampling_mode(signal, tkp.SAMPLING_MODE.SAMPLING_MODE_SURFACE)
print("sampling mode set: no crash", flush=True)

tkp.toolkitpy_close()
