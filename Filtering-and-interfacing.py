import pyaudio          
import numpy as np      
import serial           
import serial.tools.list_ports  
import time             
import threading        
import argparse          
import wave           
import os               
from datetime import datetime   
from scipy import signal   

class AudioBridge:

    def __init__(self, mode, port=None, baud_rate=115200, sample_rate=8000, packet_size=30):

        self.mode = mode
        self.port = port
        self.baud_rate = baud_rate
        self.sample_rate = sample_rate
        self.ser = None                      
        self.audio = pyaudio.PyAudio()    
        self.running = False                
        self.packet_size = packet_size       # Number of samples per transmission packet
        
        #start and end markers
        self.PACKET_START = 0xAA  # Binary: 10101010 - distinctive pattern
        self.PACKET_END = 0x55    # Binary: 01010101 - opposite pattern
        
    def connect_serial(self):   #selecting port
        if not self.port:
            self.port = self._find_port()
            
        try:
            self.ser = serial.Serial(self.port, self.baud_rate, timeout=1)
            print(f"Connected to Arduino on {self.port}")
            time.sleep(2)  
            return True
        except Exception as e:
            print(f"Error connecting to {self.port}: {e}")
            return False
            
    def _find_port(self):
 
        # Get list of all available serial ports
        ports = list(serial.tools.list_ports.comports())
        
        if not ports:
            # No serial ports were detected on the system
            raise Exception("No serial ports found")
            
        # Display available ports to user
        print("\nAvailable serial ports:")
        for i, port in enumerate(ports):
            print(f"{i}: {port.device} - {port.description}")
            
        # Let user select a port by number
        choice = input("Select port number: ")
        try:
            port_idx = int(choice.strip())
            if 0 <= port_idx < len(ports):
                return ports[port_idx].device
            else:
                raise Exception(f"Invalid selection: {port_idx}")
        except (ValueError, IndexError) as e:
            raise Exception(f"Invalid port selection: {e}")
            
    def start_transmitter(self, record_file=None):
        #transmitter mode
        # Connect to Arduino/serial device
        if not self.connect_serial():
            return
            
        self.running = True
        
        # Define audio parameters
        FORMAT = pyaudio.paInt16     # 16-bit audio format
        CHANNELS = 1                 # Mono audio
        CHUNK = self.packet_size     # Samples per buffer/packet
        
        # Create and configure audio input stream from microphone
        stream = self.audio.open(format=FORMAT,
                                channels=CHANNELS,
                                rate=self.sample_rate,
                                input=True,
                                frames_per_buffer=CHUNK)
        
        # Setup recording to file if requested
        wf = None
        if record_file:
            # Create directory if it doesn't exist
            os.makedirs(os.path.dirname(os.path.abspath(record_file)), exist_ok=True)
            wf = wave.open(record_file, 'wb')
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(self.audio.get_sample_size(FORMAT))
            wf.setframerate(self.sample_rate)
        
        print("Audio transmission started, press Ctrl+C to stop")
        
        # Statistics tracking
        packet_count = 0
        start_time = time.time()
        
        try:
            while self.running:
                # Read audio chunk from microphone
                data = stream.read(CHUNK, exception_on_overflow=False)
                
                # Save raw audio to file if recording enabled
                if wf:
                    wf.writeframes(data)
                
                # Convert raw bytes to numpy array of 16-bit integers
                audio_samples = np.frombuffer(data, dtype=np.int16)
                
                # Apply simple volume boost (multiply by 2)
                # np.clip prevents values from exceeding int16 range after amplification
                audio_samples = np.clip(audio_samples * 2, -32768, 32767)
                
                # Convert 16-bit audio (-32768 to 32767) to 8-bit (0-255) for transmission
                # First normalize to -1.0 to 1.0, then scale to 0-255 range
                audio_samples = ((audio_samples / 32767.0) * 127.0 + 128.0).astype(np.uint8)
                
                # Create packet with start/end markers for reliable transmission
                packet = bytearray([self.PACKET_START])  # Start marker
                packet.extend(audio_samples)             # Audio data
                packet.append(self.PACKET_END)           # End marker
                
                # Send audio packet to Arduino/serial device
                self.ser.write(packet)
                packet_count += 1
                
                # Display transmission statistics periodically
                if packet_count % 500 == 0:
                    elapsed = time.time() - start_time
                    rate = packet_count / elapsed if elapsed > 0 else 0
                    print(f"Sent {packet_count} packets ({rate:.1f} packets/sec)")
                    
        except KeyboardInterrupt:
            # Handle user interrupt (Ctrl+C)
            print("\nTransmission stopped ")
        except Exception as e:
            # Handle other errors
            print(f"Error during transmission: {e}")
        finally:
            # Clean up resources
            self.running = False
            stream.stop_stream()
            stream.close()
            if wf:
                wf.close()
                print(f"Recording saved to {record_file}")
            self.ser.close()
            self.audio.terminate()
            print("Transmitter stopped")
    
    def start_receiver(self, output_file=None):
        """
        Start the audio receiver mode.
        Receives audio data via serial, processes it, and plays through speakers.
        
        Args:
            output_file: Optional path to save received audio
        """
        # Connect to Arduino/serial device
        if not self.connect_serial():
            return
            
        self.running = True
        
        # Define audio parameters
        FORMAT = pyaudio.paUInt8     # 8-bit audio format (what we receive)
        CHANNELS = 1                 # Mono audio
        CHUNK = self.packet_size     # Samples per buffer/packet
        
        # Create and configure audio output stream to speakers
        stream = self.audio.open(format=FORMAT,
                               channels=CHANNELS,
                               rate=self.sample_rate,
                               output=True,
                               frames_per_buffer=CHUNK)
        
        # Setup recording to file if requested
        wf = None
        if output_file:
            # Create directory if it doesn't exist
            os.makedirs(os.path.dirname(os.path.abspath(output_file)), exist_ok=True)
            wf = wave.open(output_file, 'wb')
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(1)  # 8-bit audio = 1 byte per sample
            wf.setframerate(self.sample_rate)
        
        print("Receiving audio...")
        print(f"Expected packet size: {self.packet_size}")
        print("Press Ctrl+C to stop")
        
        # Serial parsing state machine variables
        in_packet = False            # Whether we're currently inside a packet
        packet_buffer = bytearray()  # Buffer to collect packet data
        
        # Statistics tracking
        packet_count = 0
        start_time = time.time()
        
        # Simple noise suppression configuration
        # Values below this threshold will be silenced to reduce background noise
        noise_floor = 5  # Threshold below which we consider something silence/noise
        
        try:
            while self.running:
                # Check if data is available on serial port
                if self.ser.in_waiting > 0:
                    # Read all available bytes at once for efficiency
                    data = self.ser.read(self.ser.in_waiting)
                    # Process each byte in the received data
                    for byte in data:
                        # Start of packet detected
                        if byte == self.PACKET_START:
                            in_packet = True
                            packet_buffer = bytearray()  # Clear buffer for new packet
                        # Inside packet processing
                        elif in_packet:
                            # End of packet detected
                            if byte == self.PACKET_END:
                                in_packet = False
                                
                                # Process audio packet if we have data
                                if len(packet_buffer) > 0:
                                    # Handle packets of unexpected size
                                    if len(packet_buffer) < self.packet_size:
                                        # Pad with silence (128 = middle/silence in 8-bit audio)
                                        packet_buffer.extend([128] * (self.packet_size - len(packet_buffer)))
                                    elif len(packet_buffer) > self.packet_size:
                                        # Trim excess data
                                        packet_buffer = packet_buffer[:self.packet_size]
                                    
                                    # Convert byte buffer to numpy array for processing
                                    audio_samples = np.frombuffer(bytes(packet_buffer), dtype=np.uint8).astype(np.float32)
                                    
                                    # SIMPLE PROCESSING - basic noise gate
                                    # Center around zero (convert 0-255 range to -128 to 127)
                                    centered = audio_samples - 128
                                    
                                    # Apply noise gate - suppress values below threshold
                                    mask = np.abs(centered) < noise_floor
                                    centered[mask] = 0  # Set quiet sounds to silence
                                    
                                    # Convert back to uint8 format (0-255) for playback
                                    audio_samples = (centered + 128).astype(np.uint8)
                                    
                                    # Play processed audio through speakers
                                    stream.write(bytes(audio_samples))
                                    
                                    # Record to file if enabled
                                    if wf:
                                        wf.writeframes(bytes(audio_samples))
                                    
                                    packet_count += 1
                                    
                                    # Display reception statistics periodically
                                    if packet_count % 500 == 0:
                                        elapsed = time.time() - start_time
                                        rate = packet_count / elapsed if elapsed > 0 else 0
                                        print(f"Received {packet_count} packets ({rate:.1f} packets/sec)")
                            else:
                                # Add byte to current packet buffer
                                packet_buffer.append(byte)
                
                # Small delay to prevent CPU hogging in the loop
                time.sleep(0.001)
                
        except KeyboardInterrupt:
            # Handle user interrupt (Ctrl+C)
            print("\nReception stopped by user")
        except Exception as e:
            # Handle other errors
            print(f"Error during reception: {e}")
        finally:
            # Clean up resources
            self.running = False
            stream.stop_stream()
            stream.close()
            if wf:
                wf.close()
                print(f"Recording saved to {output_file}")
            self.ser.close()
            self.audio.terminate()
            print("Receiver stopped")

def process_recorded_audio(input_file, output_file):
   #we are applying a bandpass filter here:
    print(f"Processing {input_file} to {output_file}")
    #file handling:
    with wave.open(input_file, 'rb') as wf:
        # Extract audio parameters from file header
        n_channels = wf.getnchannels()       # Number of audio channels
        sample_width = wf.getsampwidth()     # Bytes per sample
        sample_rate = wf.getframerate()      # Samples per second
        n_frames = wf.getnframes()           # Total number of samples
        raw_data = wf.readframes(n_frames)   # Read all audio data
    
    # convert all bytes into numpy arrays
    if sample_width == 1:  # 8-bit 
        data = np.frombuffer(raw_data, dtype=np.uint8)
        data = data.astype(np.float32) - 128  # Convert to -128 to 127 range
    else:  # 16-bit 
        data = np.frombuffer(raw_data, dtype=np.int16)
        data = data.astype(np.float32)  # Convert to float for processing
    
    # We are applying bandpass to enhance the freq b/w audible range (300-3000Hz)
    # using a butterworth filter:
    # - The frequencies are normalized by Nyquist frequency (sample_rate/2)
    # - 300Hz and 3000Hz are typical voice frequency range
    b, a = signal.butter(2, [300/(sample_rate/2), 3000/(sample_rate/2)], 'bandpass')
    
    # 2. Apply the filter to the audio data
    filtered = signal.lfilter(b, a, data)
    
    # Amplify with a gain of 2.0
    gain = 2.0  
    amplified = filtered * gain
    
    # Convert back to original format with appropriate clipping
    if sample_width == 1:  # 8-bit audio
        # Clip to valid range and convert back to uint8
        output_data = (np.clip(amplified, -128, 127) + 128).astype(np.uint8)
    else:  # 16-bit audio
        # Clip to valid range and convert back to int16
        output_data = np.clip(amplified, -32768, 32767).astype(np.int16)
    
    # Write processed audio to output file
    with wave.open(output_file, 'wb') as wf:
        wf.setnchannels(n_channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(output_data.tobytes())
    
    print(f"Processing complete: {output_file}")

def main():
    """
    Main function that parses command line arguments and runs the appropriate mode.
    """
    # Configure command line argument parser
    parser = argparse.ArgumentParser(description="Audio Bridge for Laptop-to-Laptop Audio System")
    parser.add_argument("mode", choices=["tx", "rx", "process"], 
                        help="Operation mode: tx (transmitter), rx (receiver), or process (process recorded file)")
    parser.add_argument("-p", "--port", help="Serial port (will prompt if not specified)")
    parser.add_argument("-r", "--rate", type=int, default=8000, help="Audio sample rate (default: 8000)")
    parser.add_argument("-f", "--file", help="Record to/from file (depending on mode)")
    parser.add_argument("-o", "--output", help="Output file for processed audio (with process mode)")
    parser.add_argument("--packet-size", type=int, default=30, help="Packet size (default: 30)")
    
    # Parse command line arguments
    args = parser.parse_args()
    
    try:
        # Handle process mode separately
        if args.mode == "process":
            if not args.file or not args.output:
                print("Error: Both input (-f) and output (-o) files must be specified for process mode")
                return
            # Process existing audio file
            process_recorded_audio(args.file, args.output)
        else:
            # Create AudioBridge instance with specified parameters
            bridge = AudioBridge(args.mode, port=args.port, sample_rate=args.rate, packet_size=args.packet_size)
            
            # Start appropriate mode (transmitter or receiver)
            if args.mode == "tx":
                bridge.start_transmitter(record_file=args.file)
            else:
                bridge.start_receiver(output_file=args.file)
    except Exception as e:
        # Handle any uncaught exceptions
        print(f"Error: {e}")

# Entry point - run main() when script is executed directly
if __name__== "__main__":
    main()