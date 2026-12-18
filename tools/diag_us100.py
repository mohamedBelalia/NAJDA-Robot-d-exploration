"""NAJDA - Diagnostic bas niveau du capteur ultrason (Trig GPIO23 pin 16, Echo GPIO24 pin 18).
Lancer :  python tools/diag_us100.py   (arrêter app.py avant)"""
import time
from gpiozero import DigitalInputDevice, DigitalOutputDevice

trig = DigitalOutputDevice(23, initial_value=False)
echo = DigitalInputDevice(24, pull_up=None, active_state=True)
samples = []
for _ in range(200):
    samples.append(echo.value)
    time.sleep(0.001)
print(f"Echo au repos : HIGH {sum(samples) / len(samples) * 100:.0f}% du temps")
results = []
for i in range(10):
    trig.on(); time.sleep(0.00001); trig.off()
    t0 = time.perf_counter(); rise = fall = None
    while time.perf_counter() - t0 < 0.05:
        if rise is None and echo.value:
            rise = time.perf_counter()
        elif rise is not None and not echo.value:
            fall = time.perf_counter(); break
    if rise and fall:
        cm = (fall - rise) * 34300 / 2
        results.append(cm)
        print(f"Mesure {i + 1:2d} : impulsion {(fall - rise) * 1e6:6.0f} us -> {cm:6.1f} cm")
    else:
        print(f"Mesure {i + 1:2d} : pas d'écho")
    time.sleep(0.1)
if not results:
    print("\nAUCUN ÉCHO : vérifier VCC (5 V), GND, Trig pin 16, Echo -> pont diviseur -> pin 18")
elif max(results) - min(results) < 0.5:
    print("\nVALEUR TOUJOURS IDENTIQUE : le capteur ne mesure pas vraiment "
          "(capteur abîmé, colle sur les cylindres, ou capteur trop proche d'une surface)")
else:
    print(f"\nCAPTEUR OK : {min(results):.0f} à {max(results):.0f} cm")
