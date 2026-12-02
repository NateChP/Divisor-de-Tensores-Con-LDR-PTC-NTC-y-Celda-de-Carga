
// ---------------- Pines ----------------
#define PIN_LDR 34
#define PIN_NTC 35
#define PIN_PTC 32
#define PIN_LED 25

// ---------------- Parámetros ----------------
const float VCC = 3.3;
const int   N_MUESTRAS = 16;      // promedio para reducir el ruido del ADC

const float R_FIJA_LDR = 10000.0;
const float R_FIJA_NTC = 10000.0;
const float R_FIJA_PTC = 2000.0;

// Posición de cada sensor en su divisor:
//   true  = el sensor está ABAJO (entre el nodo y GND)
//   false = el sensor está ARRIBA (entre 3.3V y el nodo)
// Si la luz o la temperatura te salen invertidas, cambia el valor de ese sensor.
const bool LDR_ABAJO = true;
const bool NTC_ABAJO = false;
const bool PTC_ABAJO = true;

// NTC 10K B3950 (ecuación Beta)
const float NTC_NOMINAL  = 10000.0;
const float NTC_BETA     = 3950.0;
const float TEMP_NOMINAL = 25.0;

// PTC tipo KTY81-2xx: R25 ~ 2 kOhm, coef. ~0.79 %/K (aproximación lineal).
// Si tu PTC es otro, ajusta estos dos valores con su hoja de datos.
const float PTC_R25   = 2000.0;
const float PTC_ALFA  = 0.0079;

// LDR GL5528 (aprox.): R(10 lux) ~ 15 kOhm, gamma ~ 0.7.
// Es una estimación: compárala con un luxómetro (app del celular) y ajusta.
const float LDR_R10   = 15000.0;
const float LDR_GAMMA = 0.7;

// Umbrales del LED
const float UMBRAL_LUX_OSCURO   = 20.0;
const float UMBRAL_TEMP_ALTA_C  = 40.0;

// Promedia N lecturas y devuelve ADC crudo y voltaje en V
void leerPin(int pin, int &adc, float &volt) {
  long sumaAdc = 0;
  long sumaMv  = 0;
  for (int i = 0; i < N_MUESTRAS; i++) {
    sumaAdc += analogRead(pin);
    sumaMv  += analogReadMilliVolts(pin);
  }
  adc  = sumaAdc / N_MUESTRAS;
  volt = (sumaMv / (float)N_MUESTRAS) / 1000.0;
}

// Calcula la resistencia y la potencia (mW) del sensor según su posición en el divisor
void calcularSensor(float vNodo, float rFija, bool sensorAbajo, float &rSensor, float &pSensor_mW) {
  float i;
  if (sensorAbajo) {            // 3.3V - R fija - nodo - SENSOR - GND
    i = (VCC - vNodo) / rFija;
    rSensor = vNodo / i;
    pSensor_mW = vNodo * i * 1000.0;
  } else {                      // 3.3V - SENSOR - nodo - R fija - GND
    i = vNodo / rFija;
    rSensor = (VCC - vNodo) / i;
    pSensor_mW = (VCC - vNodo) * i * 1000.0;
  }
}

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println(F(">>> Iniciando ESP32 (LDR + NTC + PTC)"));

  analogReadResolution(12);
  analogSetPinAttenuation(PIN_LDR, ADC_11db);
  analogSetPinAttenuation(PIN_NTC, ADC_11db);
  analogSetPinAttenuation(PIN_PTC, ADC_11db);

  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, LOW);

  // Prueba del LED: parpadea 3 veces al arrancar
  for (int i = 0; i < 3; i++) {
    digitalWrite(PIN_LED, HIGH); delay(200);
    digitalWrite(PIN_LED, LOW);  delay(200);
  }
}

void loop() {
  int ldrADC, ntcADC, ptcADC;
  float ldrV, ntcV, ptcV;
  leerPin(PIN_LDR, ldrADC, ldrV);
  leerPin(PIN_NTC, ntcADC, ntcV);
  leerPin(PIN_PTC, ptcADC, ptcV);

  // Evita divisiones por cero en los extremos del ADC
  float vL = constrain(ldrV, 0.01, VCC - 0.01);
  float vN = constrain(ntcV, 0.01, VCC - 0.01);
  float vP = constrain(ptcV, 0.01, VCC - 0.01);

  // ---- LDR ----
  float rLDR, pLDR;
  calcularSensor(vL, R_FIJA_LDR, LDR_ABAJO, rLDR, pLDR);
  float lux = 10.0 * pow(LDR_R10 / rLDR, 1.0 / LDR_GAMMA);

  // ---- NTC ----
  float rNTC, pNTC;
  calcularSensor(vN, R_FIJA_NTC, NTC_ABAJO, rNTC, pNTC);
  float tempK = 1.0 / (1.0 / (TEMP_NOMINAL + 273.15) +
                        (1.0 / NTC_BETA) * log(rNTC / NTC_NOMINAL));
  float tempNTC = tempK - 273.15;

  // ---- PTC ----
  float rPTC, pPTC;
  calcularSensor(vP, R_FIJA_PTC, PTC_ABAJO, rPTC, pPTC);
  float tempPTC = TEMP_NOMINAL + ((rPTC / PTC_R25) - 1.0) / PTC_ALFA;

  // ---- LED indicador ----
  bool oscuro   = (lux < UMBRAL_LUX_OSCURO);
  bool caliente = (tempNTC > UMBRAL_TEMP_ALTA_C) || (tempPTC > UMBRAL_TEMP_ALTA_C);
  bool ledActivo = oscuro || caliente;
  digitalWrite(PIN_LED, ledActivo ? HIGH : LOW);

  // ---- Bloque legible (sin comas) ----
  Serial.println(F("---------------------------------------------"));
  Serial.print(F("LDR | V: "));  Serial.print(ldrV, 3);
  Serial.print(F(" | R: "));     Serial.print(rLDR, 0);
  Serial.print(F(" ohm | Lux: ")); Serial.print(lux, 0);
  Serial.print(F(" | P: "));     Serial.print(pLDR, 3); Serial.println(F(" mW"));
  Serial.print(F("NTC | V: "));  Serial.print(ntcV, 3);
  Serial.print(F(" | R: "));     Serial.print(rNTC, 0);
  Serial.print(F(" ohm | T: ")); Serial.print(tempNTC, 2);
  Serial.print(F(" C | P: "));   Serial.print(pNTC, 3); Serial.println(F(" mW"));
  Serial.print(F("PTC | V: "));  Serial.print(ptcV, 3);
  Serial.print(F(" | R: "));     Serial.print(rPTC, 0);
  Serial.print(F(" ohm | T: ")); Serial.print(tempPTC, 2);
  Serial.print(F(" C | P: "));   Serial.print(pPTC, 3); Serial.println(F(" mW"));
  Serial.print(F("LED | "));     Serial.println(ledActivo ? "ENCENDIDO" : "APAGADO");

  // ---- Línea CSV (16 campos) ----
  Serial.print(ldrADC);     Serial.print(",");
  Serial.print(ldrV, 3);    Serial.print(",");
  Serial.print(rLDR, 1);    Serial.print(",");
  Serial.print(lux, 1);     Serial.print(",");
  Serial.print(pLDR, 4);    Serial.print(",");
  Serial.print(ntcADC);     Serial.print(",");
  Serial.print(ntcV, 3);    Serial.print(",");
  Serial.print(rNTC, 1);    Serial.print(",");
  Serial.print(tempNTC, 2); Serial.print(",");
  Serial.print(pNTC, 4);    Serial.print(",");
  Serial.print(ptcADC);     Serial.print(",");
  Serial.print(ptcV, 3);    Serial.print(",");
  Serial.print(rPTC, 1);    Serial.print(",");
  Serial.print(tempPTC, 2); Serial.print(",");
  Serial.print(pPTC, 4);    Serial.print(",");
  Serial.println(ledActivo ? 1 : 0);

  delay(500);
}