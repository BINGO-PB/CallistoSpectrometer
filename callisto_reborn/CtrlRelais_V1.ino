// CtrlRelais_V1.ino, Christian Monstein, 14.06.2022
// Meant to control a bunch of electro-mechnaical relais

#include <Time.h>
#include <math.h>
#include  <util/parity.h>
#include <Wire.h>
#include <SoftwareSerial.h>

char Version[]="CtrlRelais_V1.ino, 2022-09-09/cm"; // Version

int datapin1 = 0; // 8
int datapin2 = 1; // 9
int datapin3 = 2; // 9
int datapin4 = 3; // 9
int datapin5 = 4; // 9

int wait = 50000000; // us relais activation

char tempbuf[80];  // keeps the command temporary until CRLF
String buffer;

void setup() {
 Serial.begin(9600);
 pinMode(datapin1,OUTPUT); // Relais auf K1 Antenna
 pinMode(datapin2,OUTPUT); // Relais auf K2 Calibration
 pinMode(datapin3,OUTPUT); // Relais auf K3 Texcess
 pinMode(datapin4,OUTPUT); // Relais auf K4 Texcess/4
 pinMode(A2,OUTPUT); // Relais auf K5 Noise source
}

void loop() {
        while (Serial.available() > 0)
        {
          int tmp;
          char st[20];
          char rx = Serial.read();  // read a single charecter
          buffer += rx;  //add character to the string buffer
          //Serial.print(rx);
         
          if ((rx == '\n') || (rx == '\r'))
          {
            buffer.toCharArray(tempbuf, 40);
            if (buffer.startsWith("ant")) //  Relais auf K1 Antenna
            {
                digitalWrite(datapin1,HIGH);
                delayMicroseconds(wait);
                //delay(1000);
                digitalWrite(datapin1,LOW);
            } else
            if (buffer.startsWith("cal")) // Relais auf K2 Calibration
            {
                digitalWrite(datapin2,HIGH);
                delayMicroseconds(wait);
                //delay(1000);
                digitalWrite(datapin2,LOW);
            } else      
            if (buffer.startsWith("hot")) // Relais auf K3 Texcess
            {
                digitalWrite(datapin3,HIGH);
                delayMicroseconds(wait);
                //delay(1000);
                digitalWrite(datapin3,LOW);
            } else      
            if (buffer.startsWith("warm")) // Relais auf K4 Texcess/4
            {
                digitalWrite(datapin4,HIGH);
                delayMicroseconds(wait);
                //delay(1000);
                digitalWrite(datapin4,LOW);
            } else      
            if (buffer.startsWith("ns-on")) // Relais auf K5 Noise source on
            {
                digitalWrite(A2,HIGH);
                delayMicroseconds(50);
            } else      
            if (buffer.startsWith("ns-off")) // Relais auf K6 Noise source off
            {
                digitalWrite(A2,LOW);
                delayMicroseconds(50);
            } else      
            if (buffer.startsWith("-v")) // Check version of Arduino software
            {
               Serial.println(Version);
            } else
            if (buffer.startsWith("-h"))
            {
                Serial.println("Arduino Micro to control a bunch of relais.");
                Serial.println(Version);
                Serial.println("Command for antenna: ant");
                Serial.println("Command for calibration: cal");
                Serial.println("Command for Texcess: hot");
                Serial.println("Command for Texcess-6dB: warm");
                Serial.println("Ignite noise source: ns-on");
                Serial.println("Noise source off: ns-off");
                Serial.println("-v sends software version");
                Serial.println("-h sends this help text");
            } 
            buffer = "";  //erase buffer for next command
          }
          
        }


}
