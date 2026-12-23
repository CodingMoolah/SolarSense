import os

base_dir = os.path.dirname(os.path.abspath(__file__))
frontend_dir = os.path.join(os.path.dirname(base_dir), "frontend")

serial_port = None
baud_rate = 9600

host = "127.0.0.1"
port = 5050

database_file = os.path.join(base_dir, "solarsense.db")
simulated_database_file = os.path.join(base_dir, "solarsense-simulated.db")

rated_voltage = 6.0
dark_voltage = 0.5
loss_threshold = 15
temperature_threshold = 50
