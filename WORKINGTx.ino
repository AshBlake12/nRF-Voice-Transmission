// Transmitter 

#include <SPI.h>
#include <RF24.h>

RF24 radio(9, 10);
const byte address[][6] = {"AUDIO1", "AUDIO2"};

// packet structure
#define PACKET_SIZE 32      
#define HEADER_SIZE 2      // 1 byte sequence number + 1 byte flags
#define PAYLOAD_SIZE (PACKET_SIZE - HEADER_SIZE)

// Buffers for audio data
uint8_t audioPacket[PACKET_SIZE];
uint8_t seqNum = 0;

// Serial receive buffer
#define SERIAL_BUFFER_SIZE 256
uint8_t serialBuffer[SERIAL_BUFFER_SIZE];
int serialBufferIndex = 0;

// Serial packet markers
#define PACKET_START_MARKER 0xAA
#define PACKET_END_MARKER 0x55

// Status tracking
unsigned long packetsReceived = 0;
unsigned long packetsSent = 0;
unsigned long lastStatusTime = 0;

void setup() {
  Serial.begin(115200);
  while (!Serial);   
  
  if (!radio.begin()) {
    Serial.println("Radio failed to initialize!");
    while (1);  
  }

  radio.setPALevel(RF24_PA_MAX);       
  radio.setDataRate(RF24_2MBPS);      
  radio.setChannel(76);                
  radio.openWritingPipe(address[0]);
  radio.openReadingPipe(1, address[1]);
  radio.stopListening();              
  
  Serial.println("Audio Transmitter Ready");
}

void loop() {
  
  readSerialData();
  
  if (millis() - lastStatusTime > 1000) {
    lastStatusTime = millis();
    Serial.print("Stats - Packets Received: ");
    Serial.print(packetsReceived);
    Serial.print(", Packets Sent: ");
    Serial.println(packetsSent);
    packetsReceived = 0;
    packetsSent = 0;
  }
}

void readSerialData() {
  while (Serial.available() > 0) {
    uint8_t inByte = Serial.read();
    
    // Look for start marker
    if (inByte == PACKET_START_MARKER && serialBufferIndex == 0) {
      serialBuffer[serialBufferIndex++] = inByte;
    }
    // Process bytes inside a packet
    else if (serialBufferIndex > 0) {
      // Store byte
      if (serialBufferIndex < SERIAL_BUFFER_SIZE) {
        serialBuffer[serialBufferIndex++] = inByte;
      }
      
      // Check for end marker
      if (inByte == PACKET_END_MARKER) {
        processAudioPacket();
        serialBufferIndex = 0;   
      }
    }
  }
}

void processAudioPacket() {
  // Format: AA [data] 55
  
  if (serialBufferIndex < 3) {
    
    return;
  }
  packetsReceived++;
  
  int dataLength = serialBufferIndex - 2;  // Exclude markers
  int bytesToSend = min(dataLength, PAYLOAD_SIZE);
  
  // Clear radio packet buffer
  memset(audioPacket, 0, PACKET_SIZE);
  
  // Add header
  audioPacket[0] = seqNum++;          // Sequence number
  audioPacket[1] = 0;                 // Flags (0 = normal data)
  
  // Copy audio data into radio packet
  for (int i = 0; i < bytesToSend; i++) {
    audioPacket[i + HEADER_SIZE] = serialBuffer[i + 1];   
  }
  
  // Send audio packet
  if (radio.write(audioPacket, PACKET_SIZE)) {
    packetsSent++;
  }
}