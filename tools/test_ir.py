"""NAJDA - test du capteur IR arrière (HW-201) sur GPIO17 (pin 11).
Lancer : python tools/test_ir.py   (Ctrl+C pour arrêter)"""
from time import sleep
from gpiozero import DigitalInputDevice

ir = DigitalInputDevice(17, pull_up=None, active_state=False)  # LOW = obstacle

print("Test capteur IR (GPIO17) - Ctrl+C pour arrêter\n")
last = None
try:
    while True:
        state = "OBSTACLE  ■" if ir.value else "libre     □"
        if state != last:
            print(state)
            last = state
        sleep(0.05)
except KeyboardInterrupt:
    print("\nFin du test")
