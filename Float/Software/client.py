import socket
import threading
import os
import time
import csv

ESP32_IP = "192.168.4.1"
PORT = 1234
telemetryPath = "telemetry.csv"
logPath = "log.csv"

class Client():
    def __init__(self, ip=ESP32_IP, port=PORT, 
                telemetryWriter=None, logWriter=None,
                telemetryFile=None, logFile=None):
        self.ESP32_IP = ip
        self.PORT = port
        self.running = False
        self.telemetryWriter=telemetryWriter
        self.logWriter=logWriter
        self.telemetryFile = telemetryFile
        self.logFile = logFile

    def start(self):
        print("Connecting to ESP32...")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.connect((self.ESP32_IP, self.PORT))
        except Exception as e:
            print("Connection failed:", e)
            return
        self.running = True

        print("Connected to ESP32\n")
        print("Commands:")
        print("start, stop, pumpin, pumpout, readPressure, stopPressure, setTargets,<depth1>,<depth2>...\n")

        print("Starting telemetry receiver...")
        threading.Thread(target=self.receive_loop, args=(self.sock,), daemon=True).start()

        # Run send loop in main thread
        print("Ready to send commands. Type 'exit' to quit.")
        self.send_loop(self.sock)

    def receive_loop(self, sock):
        """Continuously receive telemetry from ESP32."""
        buffer = ""
        while self.running:
            try:
                data = sock.recv(4096)
                if not data:
                    print("Connection closed")
                    self.running = False
                    break
                buffer += data.decode(errors="ignore")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    self.parse_line(line.strip())

            except Exception as e:
                print("Receive error:", e)
                self.running = False
                break

    def parse_line(self, line):
        """Parse a telemetry or log line and write to the appropriate CSV."""
        if not line:
            return
        parts = line.split(",")
        if len(parts) == 4:
            print(parts)
            try:
                self.telemetryWriter.writerow({
                    'time': parts[0],
                    'temperature': parts[1],
                    'pressure':    parts[2],
                    'depth':       parts[3],
                })
                self.telemetryFile.flush()
            except Exception as e:
                print("Telemetry parse error:", e)
        else:
            self.logWriter.writerow({
                'time': parts[0],
                'log': parts[1:]
            })
            self.logFile.flush()

    def send_loop(self, sock):
        """Allow user to send commands."""
        while self.running:
            try:
                cmd = input("> ")

                if cmd.lower() == "exit":
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except:
                        pass
                    sock.close()
                    self.running = False
                    break

                sock.sendall((cmd + "\n").encode())
            except KeyboardInterrupt:
                self.running = False
                break
            except Exception as e:
                print("Send error:", e)
                self.running = False
                break
    def close(self):
        self.running = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except:
            pass
        self.sock.close()
        print("Client disconnected")

def open_csv(path, fields):
    """Open a CSV file, write header only if the file is new/empty."""
    is_new = not os.path.exists(path) or os.path.getsize(path) == 0
    f = open(path, "a", newline="")
    writer = csv.DictWriter(f, fieldnames=fields)
    if is_new:
        writer.writeheader()
    return f, writer

if __name__ == "__main__":
    telemetryFile, telemetryWriter = open_csv(telemetryPath, ['time', 'temperature', 'pressure', 'depth'])
    logFile, logWriter = open_csv(logPath, ['time', 'log'])

    try:
        while True:
            client = Client(
                ip=ESP32_IP, port=PORT,
                telemetryWriter=telemetryWriter, logWriter=logWriter,
                telemetryFile=telemetryFile, logFile=logFile,
            )
            try:
                client.start()
            except KeyboardInterrupt:
                print("\nExiting...")
                client.close()
                break
            print("Reconnecting in 3 seconds...")
            time.sleep(3)
    finally:
        telemetryFile.close()
        logFile.close()