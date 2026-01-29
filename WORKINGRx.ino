// Receiver

#include <SPI.h>
#include <RF24.h>

#define STATUS_LED 4

RF24 radio(9, 10);
const byte address[][6] = {"AUDIO1", "AUDIO2"};

// packet structure
#define PACKET_SIZE 32     
#define HEADER_SIZE 2      // 1 byte sequence number + 1 byte flags
#define PAYLOAD_SIZE (PACKET_SIZE - HEADER_SIZE)

// Buffer for audio data
uint8_t radioPacket[PACKET_SIZE];

// markers
#define PACKET_START_MARKER 0xAA
#define PACKET_END_MARKER 0x55

// Status tracking
unsigned long packetsReceived = 0;
unsigned long packetsSent = 0;
unsigned long lastStatusTime = 0;
uint8_t lastSeqNum = 0;
unsigned long droppedPackets = 0;

// Buffer for detecting signal loss
unsigned long lastPacketTime = 0;
const unsigned long SIGNAL_TIMEOUT = 1000;  // 1 second timeout
bool signalActive = false;

void setup() {  
  Serial.begin(115200);
  // Setup status LED
  pinMode(STATUS_LED, OUTPUT); //so when initialisation happens we expect to see the bulb go high and then low
  digitalWrite(STATUS_LED, LOW);
  
  // Initializing nrf
  if (!radio.begin()) {
    // Flash LED for error
    while (1) {
      digitalWrite(STATUS_LED, HIGH);
      delay(300);
      digitalWrite(STATUS_LED, LOW);
      delay(300);
    }
  }
  
  radio.setPALevel(RF24_PA_MAX);     
  radio.setDataRate(RF24_2MBPS);       
  radio.setChannel(76);                //avail 0-125
  radio.openWritingPipe(address[1]);
  radio.openReadingPipe(1, address[0]);
  radio.startListening();             
  
  Serial.println("Audio Receiver Ready");
}

void loop() {
  if (radio.available()) {
    // We have data, read it
    radio.read(radioPacket, PACKET_SIZE);
    
    if (!signalActive) {
      signalActive = true;
      Serial.println("Signal acquired");
    }
    lastPacketTime = millis();
    digitalWrite(STATUS_LED, HIGH);  // LED high when transmission takes place
    
    //Sequence logik => //finds out packets that are lost
    uint8_t seqNum = radioPacket[0];
    if (seqNum != (lastSeqNum + 1) % 256 && packetsReceived > 0) {
      droppedPackets++;
    }
    lastSeqNum = seqNum;
    
    // dump audio data into the serial
    Serial.write(PACKET_START_MARKER);
    for (int i = HEADER_SIZE; i < PACKET_SIZE; i++) {
      Serial.write(radioPacket[i]);
    }
    Serial.write(PACKET_END_MARKER);
    
    packetsReceived++;
    packetsSent++;
    
    digitalWrite(STATUS_LED, LOW);  // Turn LED off after sending
  }
  
  // Check for signal loss
  if (signalActive && (millis() - lastPacketTime > SIGNAL_TIMEOUT)) {
    signalActive = false;
    Serial.println("Signal lost");
  }
  
  // Print status every second
  if (millis() - lastStatusTime > 1000) {
    lastStatusTime = millis();
    Serial.print("Stats - Packets Received: ");
    Serial.print(packetsReceived);
    Serial.print(", Dropped: ");
    Serial.println(droppedPackets);
    packetsReceived = 0;
  }
}