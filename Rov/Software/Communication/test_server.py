import socket
import struct
import threading
import serial
import time
import json


HOST = '0.0.0.0'  # listen on all interfaces (or you can specify your laptop IP)
PORT = 5005

def make_vector():
    # Example vector; you can generate this or get it from somewhere else
    X, Y, Z = 1.0, 2.0, 3.0
    RX, RY, RZ = 0.1, 0.2, 0.3
    return [X, Y, Z, RX, RY, RZ]

def pack_vector(vec):
    # pack as 6 doubles (float64). Change format if you want another precision.
    return struct.pack('!6d', *vec)  # network byte order (big-endian)

def send_control(conn):
    while True:
        try:
                vec = make_vector()
                data = pack_vector(vec)
                conn.sendall(data)
                print("Sent vector:", vec)
                time.sleep(1.0)  # send every second
        except (BrokenPipeError, ConnectionResetError):
            print("Client disconnected")
            break

def receive_telemetry(conn):
    """Receive JSON sensor data from Jetson and print it"""
    buffer = ''
    while True:
        try:
            chunk = conn.recv(1024).decode('utf-8', errors='ignore')
            if not chunk:
                break
            buffer += chunk
            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                line = line.strip()
                if line:
                    try:
                        data = json.loads(line)
                        print(f"[TELEMETRY] depth={data.get('depth_m', '?'):.3f}m "
                              f"pressure={data.get('pressure_mbar', '?'):.1f}mbar "
                              f"ts={data.get('ts', '?')}")
                    except json.JSONDecodeError:
                        print(f"[RAW] {line}")
        except OSError:
            break

def run_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen(1)
        print(f"Server listening on port {PORT}...")
        conn, addr = s.accept()
        print(f"Jetson connected from {addr}")

        with conn:
            t1 = threading.Thread(target=receive_telemetry, args=(conn,), daemon=True)
            t2 = threading.Thread(target=send_control, args=(conn,), daemon=True)
            t1.start()
            t2.start()
            try:
                t1.join()
                t2.join()
            except KeyboardInterrupt:
                print("Shutting down")
                
if __name__ == '__main__':
    run_server()
