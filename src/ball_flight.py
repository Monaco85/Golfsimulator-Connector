"""Ballflug bis zur Landung, übertragen aus The Clubhouse (Ballflug.cs, wie in range/Schwung-3D.html).

Damit lässt sich die Länge eines Schlags in Prozent ändern: Gesucht wird das Balltempo, das die gewünschte Carry ergibt.
Einfach das Tempo um 10 % zu ändern, würde die Carry je nach Schlag um 13 bis 27 % verschieben.
"""
import math

MAX_PERCENT = 10
MPH = 2.23694
STEP = 1 / 120
RADIUS, MASS, GRAVITY = .02135, .04593, 9.81
K = .5 * 1.2 * math.pi * RADIUS ** 2 / MASS
START_HEIGHT = .032


def carry(speed_mph, vla, spin):
    """Carry in Metern auf ebenem Boden. Die Spinachse ändert die Weite nur wenig und bleibt außen vor."""
    speed, angle = speed_mph / MPH, math.radians(vla)
    vx, vy = speed * math.cos(angle), speed * math.sin(angle)
    x, y, omega = 0.0, START_HEIGHT, spin * math.pi / 30
    for _ in range(120 * 40):
        v = math.hypot(vx, vy)
        if v < .01:
            break
        ratio, reynolds = omega * RADIUS / v, v * (2 * RADIUS / 1.5e-5 / 1000)
        drag = (.205 + .1515 * math.sqrt(min(ratio, .6)) + .2635 / (1 + math.exp((reynolds - 71.6) / 5))
                - .0288 * min(1.2, max(-.3, (reynolds - 100) / 100)))
        lift = min(.281, .5957 * ratio ** .5556) if omega > .01 else 0
        ax, ay = -K * v * (drag * vx + lift * vy), -K * v * (drag * vy - lift * vx) - GRAVITY
        vx, vy = vx + ax * STEP, vy + ay * STEP
        omega *= math.exp(-8e-4 * math.hypot(vx, vy) * STEP)
        next_y = y + vy * STEP
        if next_y <= RADIUS and vy < 0:
            return x + vx * STEP * max(0.0, (y - RADIUS) / max(1e-6, y - next_y))
        x, y = x + vx * STEP, next_y
    return x


def speed_for_length(speed_mph, vla, spin, percent):
    """Balltempo in mph, mit dem der Schlag um percent weiter (oder kürzer) fliegt."""
    percent = max(-MAX_PERCENT, min(MAX_PERCENT, percent))
    if not percent or speed_mph <= 0:
        return speed_mph
    factor = 1 + percent / 100
    if vla <= 0:  # rollt nur: der Rollweg wächst mit dem Quadrat des Tempos
        return round(speed_mph * math.sqrt(factor), 2)
    target = carry(speed_mph, vla, abs(spin)) * factor
    low, high = speed_mph * .8, speed_mph * 1.25
    for _ in range(14):
        middle = (low + high) / 2
        if carry(middle, vla, abs(spin)) < target:
            low = middle
        else:
            high = middle
    return round((low + high) / 2, 2)
