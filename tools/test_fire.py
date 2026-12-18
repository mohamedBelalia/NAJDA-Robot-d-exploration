"""NAJDA - test du capteur feu / chaleur (HW-484) sur GPIO22 (pin 15).
Lancer : python tools/test_fire.py   (Ctrl+C pour arrêter)

Résultat -> config.py, SENSORS["fire"]["active_low"] :
  la valeur passe à LOW  quand on chauffe -> active_low = True
  la valeur passe à HIGH quand on chauffe -> active_low = False
(ou bouton « Inverser » dans le tableau de bord)"""
from time import sleep
from gpiozero import DigitalInputDevice

pin = DigitalInputDevice(22, pull_up=None, active_state=True)

print("Test capteur feu (GPIO22) - Ctrl+C pour arrêter\n")
last = None
try:
    while True:
        state = "HIGH (1)" if pin.value else "LOW  (0)"
        if state != last:
            print("DO =", state)
            last = state
        sleep(0.05)
except KeyboardInterrupt:
    print("\nFin du test")
