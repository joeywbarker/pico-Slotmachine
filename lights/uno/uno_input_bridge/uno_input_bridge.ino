// Optional Arduino Uno input helper for the slot machine light show.
//
// Use this if you want more inputs, 5 V-tolerant inputs, or to keep the Pico
// right next to the LEDs while the Uno sits by the machine's wiring.
// The Uno watches the optocoupler outputs and sends one word per line to the
// Pico at 9600 baud, e.g. "coin\n". The Pico treats these exactly like its own inputs.
//
// Wiring: Uno TX (D1) -> 1k -> Pico GP1, with 2k from GP1 to GND (5 V -> 3.3 V divider).
//         Uno GND -> Pico GND.
// Note: D1 is also the USB serial line, so unplug the Pico wire while uploading,
//       and the words also show in the Uno's Serial Monitor for testing.

struct In {
  uint8_t pin;
  const char *name;
  bool level;          // true: send name on active and name_end on release
  bool stable;
  bool raw;
  unsigned long changedAt;
};

// Active LOW (optocoupler output pulls the pin to GND).
In inputs[] = {
  {2, "coin",    false},
  {3, "spin",    false},
  {4, "win",     false},
  {5, "bigwin",  false},
  {6, "jackpot", false},
  {7, "door",    true},
  {8, "tilt",    true},
};
const uint8_t N = sizeof(inputs) / sizeof(inputs[0]);
const unsigned long DEBOUNCE_MS = 30;

void setup() {
  Serial.begin(9600);
  for (uint8_t i = 0; i < N; i++) {
    pinMode(inputs[i].pin, INPUT_PULLUP);
    inputs[i].stable = inputs[i].raw = digitalRead(inputs[i].pin);
    inputs[i].changedAt = millis();
    if (inputs[i].level && inputs[i].stable == LOW) {
      Serial.println(inputs[i].name);   // e.g. door already open at power-up
    }
  }
}

void loop() {
  unsigned long now = millis();
  for (uint8_t i = 0; i < N; i++) {
    In &in = inputs[i];
    bool v = digitalRead(in.pin);
    if (v != in.raw) {
      in.raw = v;
      in.changedAt = now;
    } else if (v != in.stable && now - in.changedAt >= DEBOUNCE_MS) {
      in.stable = v;
      if (v == LOW) {
        Serial.println(in.name);
      } else if (in.level) {
        Serial.print(in.name);
        Serial.println("_end");
      }
    }
  }
}
