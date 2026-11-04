/**
 * ETH Zurich - Calibration Unit (RFI Monitoring System)
 * ======================================================
 * 
 * Hardware:
 *   - MCU: ATmega16U2 (com USB nativo)
 *   - USB: Conexão com PC para receber comandos
 *   - Serial D15: Comunicação com unidade de calibração externa (relés)
 *   - Alimentação: 12V
 *
 * Firmware original: CETHZ Arduino_PrototypeV85.ino; 2016-08-17
 * Reconstruído de: calibration_corrompido.hex (engenharia reversa)
 *
 * Arquitetura:
 *   PC --[USB]--> ATmega16U2 --[Serial UART D15]--> Unidade Calibração (4 relés)
 *
 * Comandos USB (9600 8N1 via CDC):
 *   V?              - Versão do software
 *   RESET           - Reset do sistema
 *   U28             - Mede voltagem fonte de ruído + relés
 *   tcu             - Mede temperatura da placa fria
 *   UR              - Mede voltagem de contato dos RF-relés
 *   debug0/debug1   - Desliga/ativa debug
 *   echo0/echo1     - Desliga/ativa echo
 *   Tcold           - Comuta para Cold (A2 - Referência)
 *   Tsky            - Comuta para Sky (A1 - Antena)
 *   Twarm           - Comuta para Warm (+5 dB ENR)
 *   Thot            - Comuta para Hot  (+15 dB ENR)
 *   TestX           - Todos relés posição J1
 *   TestY           - Todos relés posição J2
 *   Pheat           - Peltier aquecer
 *   Pcool           - Peltier resfriar
 *   Poff            - Peltier desligado
 *   con1            - Controle temperatura automático on
 *   con0            - Controle temperatura automático off
 *   Tnom<valor>     - Temperatura nominal [K]
 *   Ttol<valor>     - Tolerância +/- [K]
 */

// ======================================================================
// Configuração de Hardware
// ======================================================================

// Pino serial D15 para unidade de calibração
// No ATmega16U2: PD5 (pino 19) configurado como UART TX ou bit-bang
// Ajuste conforme seu hardware:
#define PIN_SERIAL_TX   5   // PD5 - TX para unidade de calibração
#define PIN_SERIAL_RX   6   // PD6 - RX da unidade de calibração

// Pinos da unidade de calibração (relés via serial ou GPIO)
// Se os relés são controlados DIRETAMENTE por GPIO do ATmega16U2:
// (comente se usar serial para unidade externa)
#define PIN_RY1        2   // PB2 - Relé 1
#define PIN_RY2        3   // PB3 - Relé 2  
#define PIN_RY3        4   // PB4 - Relé 3
#define PIN_RY4        7   // PB1 - Relé 4

// Peltier (PWM)
#define PIN_PELT_HEAT  9   // PB6 - Aquecimento
#define PIN_PELT_COOL  8   // PB7 - Resfriamento
#define PIN_PELT_EN    10  // PC6 - Enable

// Sensores (ADC)
#define PIN_U28        A0  // PC0 - Leitura NoiseSource
#define PIN_UR         A1  // PC1 - Leitura contato relés
#define PIN_TCU        A2  // PC2 - Sensor temperatura

// ======================================================================
// Constantes
// ======================================================================
#define CMD_BUFFER       64
#define SERIAL_BAUD      9600
#define NUM_RELAYS       4

// Modos de operação
enum CalMode {
  MODE_SKY  = 0,  // A1 - Antena
  MODE_COLD = 1,  // A2 - Referência fria
  MODE_HOT  = 2,  // +15 dB ENR
  MODE_WARM = 3   // +5 dB ENR
};

enum PeltierMode {
  PELT_OFF  = 0,
  PELT_HEAT = 1,
  PELT_COOL = 2
};

// ======================================================================
// Variáveis Globais
// ======================================================================
char cmdBuffer[CMD_BUFFER];
uint8_t cmdIndex = 0;
bool cmdReady = false;

bool echoOn = true;
bool debugOn = false;
bool tempCtrlOn = false;

// Estado dos relés
bool ryState[NUM_RELAYS] = {false, false, false, false};

// Parâmetros de temperatura
float nominalTemp = 300.0;   // Kelvin
float tempTol = 1.0;         // Kelvin
float currentTemp = 0.0;

// Peltier
PeltierMode peltierMode = PELT_OFF;

// ======================================================================
// Protótipos
// ======================================================================
void processCmd(const char* cmd);
void setRelays(bool r1, bool r2, bool r3, bool r4);
void setMode(CalMode mode);
void sendToCalibration(const char* cmd);
float readADC(int pin);
float readTemperature();
void peltierSet(PeltierMode mode);
void printHelp();

// ======================================================================
// SETUP
// ======================================================================
void setup() {
  // Inicializa USB CDC (comunicação com PC)
  Serial.begin(SERIAL_BAUD);
  
  // Inicializa UART para unidade de calibração (D15)
  Serial1.begin(SERIAL_BAUD);
  
  // Configura pinos dos relés (se controle direto)
  pinMode(PIN_RY1, OUTPUT);
  pinMode(PIN_RY2, OUTPUT);
  pinMode(PIN_RY3, OUTPUT);
  pinMode(PIN_RY4, OUTPUT);
  setRelays(false, false, false, false);  // Sky (padrão)
  
  // Peltier
  pinMode(PIN_PELT_HEAT, OUTPUT);
  pinMode(PIN_PELT_COOL, OUTPUT);
  pinMode(PIN_PELT_EN, OUTPUT);
  peltierSet(PELT_OFF);
  
  // ADC
  pinMode(PIN_U28, INPUT);
  pinMode(PIN_UR, INPUT);
  pinMode(PIN_TCU, INPUT);
  
  // Boot
  Serial.println(F("CETHZ Arduino_PrototypeV85.ino; 2016-08-17/cm"));
  Serial.println(F("# Controller rfi-monitoring system."));
  Serial.println(F("Version: 1.0"));
  Serial.println(F("RESET"));
  Serial.println(F("reset executation"));
}

// ======================================================================
// LOOP PRINCIPAL
// ======================================================================
void loop() {
  // Processa comandos vindos do PC (via USB CDC)
  if (cmdReady) {
    cmdBuffer[cmdIndex] = '\0';
    processCmd(cmdBuffer);
    cmdIndex = 0;
    cmdReady = false;
  }
  
  // Controle automático de temperatura
  if (tempCtrlOn) {
    currentTemp = readTemperature();
    if (debugOn) {
      Serial.print(F("Tnom")); Serial.print(nominalTemp);
      Serial.print(F(" Ttol")); Serial.print(tempTol);
      Serial.print(F(" Tcur")); Serial.println(currentTemp);
    }
    
    if (currentTemp < (nominalTemp - tempTol))
      peltierSet(PELT_HEAT);
    else if (currentTemp > (nominalTemp + tempTol))
      peltierSet(PELT_COOL);
    else
      peltierSet(PELT_OFF);
  }
  
  delay(50);
}

// ======================================================================
// CONTROLE DOS RELÉS
// ======================================================================
void setRelays(bool r1, bool r2, bool r3, bool r4) {
  // Controle direto via GPIO
  digitalWrite(PIN_RY1, r1 ? HIGH : LOW);
  digitalWrite(PIN_RY2, r2 ? HIGH : LOW);
  digitalWrite(PIN_RY3, r3 ? HIGH : LOW);
  digitalWrite(PIN_RY4, r4 ? HIGH : LOW);
  
  ryState[0] = r1; ryState[1] = r2;
  ryState[2] = r3; ryState[3] = r4;
  
  // Encaminha comando para unidade externa via serial D15
  char buf[16];
  snprintf(buf, sizeof(buf), "RL %d%d%d%d", r1, r2, r3, r4);
  sendToCalibration(buf);
}

void setMode(CalMode mode) {
  switch (mode) {
    case MODE_SKY:  setRelays(false, false, ryState[2], ryState[3]); break;
    case MODE_COLD: setRelays(true,  false, ryState[2], ryState[3]); break;
    case MODE_HOT:  setRelays(ryState[0], true, true,  false); break;
    case MODE_WARM: setRelays(ryState[0], true, false, true);  break;
  }
  
  if (debugOn) {
    Serial.print(F("State of the driver-Relays="));
    for (int i = 0; i < NUM_RELAYS; i++)
      Serial.print(ryState[i] ? F("1") : F("0"));
    Serial.println();
  }
}

// ======================================================================
// PELTIER
// ======================================================================
void peltierSet(PeltierMode mode) {
  peltierMode = mode;
  switch (mode) {
    case PELT_OFF:
      digitalWrite(PIN_PELT_EN, LOW);
      analogWrite(PIN_PELT_HEAT, 0);
      analogWrite(PIN_PELT_COOL, 0);
      break;
    case PELT_HEAT:
      digitalWrite(PIN_PELT_EN, HIGH);
      analogWrite(PIN_PELT_HEAT, 255);
      analogWrite(PIN_PELT_COOL, 0);
      break;
    case PELT_COOL:
      digitalWrite(PIN_PELT_EN, HIGH);
      analogWrite(PIN_PELT_HEAT, 0);
      analogWrite(PIN_PELT_COOL, 255);
      break;
  }
}

// ======================================================================
// LEITURAS
// ======================================================================
float readADC(int pin) {
  return (analogRead(pin) * 5.0) / 1024.0;
}

float readTemperature() {
  float v = readADC(PIN_TCU);
  return v * 100.0 + 273.15;  // Exemplo LM35: 10mV/K
}

// ======================================================================
// COMUNICAÇÃO SERIAL COM UNIDADE DE CALIBRAÇÃO
// ======================================================================
void sendToCalibration(const char* cmd) {
  Serial1.println(cmd);
  if (debugOn) {
    Serial.print(F("-> Cal: "));
    Serial.println(cmd);
  }
}

// ======================================================================
// PROCESSAMENTO DE COMANDOS
// ======================================================================
void processCmd(const char* cmd) {
  char buf[CMD_BUFFER];
  strncpy(buf, cmd, CMD_BUFFER - 1);
  buf[CMD_BUFFER - 1] = '\0';
  
  size_t len = strlen(buf);
  while (len > 0 && (buf[len-1] == '\r' || buf[len-1] == '\n' || buf[len-1] == ' '))
    buf[--len] = '\0';
  if (len == 0) return;
  
  if (echoOn) {
    Serial.print(F("tcu:  "));
    Serial.println(buf);
  }
  
  if (strcmp(buf, "V?") == 0) {
    Serial.println(F("Version: 1.0"));
    return;
  }
  
  if (strcmp(buf, "RESET") == 0) {
    Serial.println(F("RESET"));
    Serial.println(F("reset executation"));
    delay(100);
    void (*resetFunc)(void) = 0;
    resetFunc();
    return;
  }
  
  if (strcmp(buf, "U28") == 0) {
    float v = readADC(PIN_U28);
    Serial.print(F("NoiseSourceVoltage="));
    Serial.print(v, 3);
    Serial.println(F(" Volt"));
    return;
  }
  
  if (strcmp(buf, "tcu") == 0) {
    currentTemp = readTemperature();
    Serial.print(F("tcu:  "));
    Serial.print(currentTemp - 273.15, 1);
    Serial.println(F(" C"));
    return;
  }
  
  if (strcmp(buf, "UR") == 0) {
    float v = readADC(PIN_UR);
    Serial.print(v, 3);
    Serial.println(F(" K"));
    return;
  }
  
  if (strcmp(buf, "debug0") == 0) { debugOn = false; Serial.println(F("Debug off")); return; }
  if (strcmp(buf, "debug1") == 0) { debugOn = true;  Serial.println(F("Debug on"));  return; }
  if (strcmp(buf, "echo0") == 0)  { echoOn = false;  Serial.println(F("Echo off"));  return; }
  if (strcmp(buf, "echo1") == 0)  { echoOn = true;   Serial.println(F("Echo on"));   return; }
  
  if (strcmp(buf, "Tcold") == 0) {
    setMode(MODE_COLD);
    sendToCalibration("MODE COLD");
    Serial.println(F("Tcold on"));
    return;
  }
  if (strcmp(buf, "Tsky") == 0) {
    setMode(MODE_SKY);
    sendToCalibration("MODE SKY");
    Serial.println(F("Tsky on"));
    return;
  }
  if (strcmp(buf, "Twarm") == 0) {
    setMode(MODE_WARM);
    sendToCalibration("MODE WARM");
    Serial.println(F("Twarm on"));
    return;
  }
  if (strcmp(buf, "Thot") == 0) {
    setMode(MODE_HOT);
    sendToCalibration("MODE HOT");
    Serial.println(F("Thot on"));
    return;
  }
  
  if (strcmp(buf, "TestX") == 0) {
    setRelays(true, true, true, true);
    sendToCalibration("TESTX");
    Serial.println(F("Test X on"));
    return;
  }
  if (strcmp(buf, "TestY") == 0) {
    setRelays(false, false, false, false);
    sendToCalibration("TESTY");
    Serial.println(F("Test Y on"));
    return;
  }
  
  if (strcmp(buf, "Pheat") == 0) { peltierSet(PELT_HEAT); Serial.println(F("Peltier heating")); return; }
  if (strcmp(buf, "Pcool") == 0) { peltierSet(PELT_COOL); Serial.println(F("Peltier cooling")); return; }
  if (strcmp(buf, "Poff")  == 0) { peltierSet(PELT_OFF);  Serial.println(F("Peltier off"));     return; }
  if (strcmp(buf, "con1") == 0)  { tempCtrlOn = true;     Serial.println(F("Temperature control active"));   return; }
  if (strcmp(buf, "con0") == 0)  { tempCtrlOn = false;    peltierSet(PELT_OFF); Serial.println(F("Temperature control off")); return; }
  
  if (strncmp(buf, "Tnom", 4) == 0) {
    float v = atof(buf + 4);
    if (v > 0) nominalTemp = v;
    Serial.print(F("Tnom")); Serial.println(nominalTemp, 1);
    return;
  }
  if (strncmp(buf, "Ttol", 4) == 0) {
    float v = atof(buf + 4);
    if (v > 0) tempTol = v;
    Serial.print(F("Ttol")); Serial.println(tempTol, 1);
    return;
  }
  
  Serial.println(F("illegal command"));
}

// ======================================================================
// SERIAL EVENT - Recebe comandos do PC via USB CDC
// ======================================================================
void serialEvent() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') {
      if (cmdIndex > 0) cmdReady = true;
    } else if (c != '\r') {
      if (cmdIndex < CMD_BUFFER - 1) cmdBuffer[cmdIndex++] = c;
    }
  }
}

// ======================================================================
// SERIAL EVENT - Recebe respostas da unidade de calibração
// ======================================================================
void serialEvent1() {
  while (Serial1.available()) {
    char c = (char)Serial1.read();
    if (debugOn) Serial.print(c);
  }
}
