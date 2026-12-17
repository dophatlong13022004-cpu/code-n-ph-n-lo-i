#include <dummy.h>

#define BANGTAI   4
#define BUZZ      5
#define SENSOR2  16
#define SENSOR1  14

#include <Servo.h> 
Servo sv1; // Gạt 55, gốc 115
Servo sv2;

void tick(int x=1, int dl1=80, int dl2=80)
{
  while(x--)
  {
    digitalWrite(BUZZ,1); delay(dl1);
    digitalWrite(BUZZ,0); delay(dl2);
  }
}

void setup() {
  Serial.begin(9600);
  pinMode(SENSOR1,INPUT_PULLUP);
  pinMode(SENSOR2,INPUT_PULLUP);
  pinMode(BUZZ,OUTPUT); tick();
  pinMode(BANGTAI,OUTPUT); analogWrite(BANGTAI,0);
  sv1.attach(13,500,2500);
  sv1.write(115);
  sv2.attach(12,500,2500);
  sv2.write(115);
}

void loop() {
  if (Serial.available())
  {
    String rev = Serial.readStringUntil('\n');
    rev.toUpperCase();
    if (rev.indexOf("START")!=-1) 
    {
      tick();
      analogWrite(BANGTAI,160);
    }
    if (rev.indexOf("STOP")!=-1) 
    {
      tick();
      analogWrite(BANGTAI,0);
      sv1.write(115); // thu
      sv2.write(115); // thu
    }
    if (rev.indexOf("VAT1")!=-1)
    {
      analogWrite(BANGTAI,160);
      while (digitalRead(SENSOR1)) delay(5);
      delay(1000);
      sv1.write(52); // gạt
      delay(1200);
      sv1.write(115); // thu
    }
    if (rev.indexOf("VAT2")!=-1)
    {
      analogWrite(BANGTAI,160);
      while (digitalRead(SENSOR2)) delay(5);
      delay(1000);
      sv2.write(55); // gạt
      delay(1200);
      sv2.write(115); // thu
    }
    if (rev.indexOf("VAT3")!=-1)
    {
      analogWrite(BANGTAI,160);
      while (digitalRead(SENSOR2)) delay(5);
      delay(1000);
    }
    if (rev.indexOf("SV1:")!=-1)
    {
      int x = rev.substring(rev.indexOf("SV1:")+4).toInt();
      sv1.write(x);
    }
    if (rev.indexOf("SV2:")!=-1)
    {
      int x = rev.substring(rev.indexOf("SV2:")+4).toInt();
      sv2.write(x);
    }
  }
}
