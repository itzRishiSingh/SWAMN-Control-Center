import time
import lgpio

# Left Motor Pins (BCM GPIO mapping)
L_RPWM = 12
L_LPWM = 13
L_REN  = 24
L_LEN  = 25

PWM_FREQ = 1000  # 1 kHz is standard for BTS7960

print("--- BTS7960 Left Motor Test ---")

# 1. Open the GPIO chip (Pi 5 uses chip 4, older Pi's use 0)
try:
    h = lgpio.gpiochip_open(4)
    print("Opened gpiochip 4 (Raspberry Pi 5)")
except:
    h = lgpio.gpiochip_open(0)
    print("Opened gpiochip 0 (Raspberry Pi 4 or older)")

try:
    # 2. Claim all 4 pins as outputs
    lgpio.gpio_claim_output(h, L_REN, 0)
    lgpio.gpio_claim_output(h, L_LEN, 0)
    lgpio.gpio_claim_output(h, L_RPWM, 0)
    lgpio.gpio_claim_output(h, L_LPWM, 0)

    # 3. Enable the H-Bridge (pulls both Enable pins HIGH)
    print("Enabling motor driver...")
    lgpio.gpio_write(h, L_REN, 1)
    lgpio.gpio_write(h, L_LEN, 1)

    # 4. Test Forward (L_RPWM)
    print("Driving FORWARD at 30% speed for 3 seconds...")
    lgpio.tx_pwm(h, L_LPWM, PWM_FREQ, 0)   # Ensure reverse is completely OFF
    lgpio.tx_pwm(h, L_RPWM, PWM_FREQ, 30)  # 30% duty cycle
    time.sleep(3)

    # 5. Stop
    print("Stopping for 2 seconds...")
    lgpio.tx_pwm(h, L_RPWM, PWM_FREQ, 0)
    time.sleep(2)

    # 6. Test Reverse (L_LPWM)
    print("Driving REVERSE at 30% speed for 3 seconds...")
    lgpio.tx_pwm(h, L_RPWM, PWM_FREQ, 0)   # Ensure forward is completely OFF
    lgpio.tx_pwm(h, L_LPWM, PWM_FREQ, 30)  # 30% duty cycle
    time.sleep(3)

    # 7. Stop completely
    print("Test complete. Stopping motor.")
    lgpio.tx_pwm(h, L_LPWM, PWM_FREQ, 0)
    lgpio.tx_pwm(h, L_RPWM, PWM_FREQ, 0)

except Exception as e:
    print(f"Error during test: {e}")

finally:
    # 8. Always disable and free the GPIO chip so the pins aren't locked
    print("Cleaning up GPIO...")
    lgpio.gpio_write(h, L_REN, 0)
    lgpio.gpio_write(h, L_LEN, 0)
    lgpio.gpiochip_close(h)
    print("Done!")
