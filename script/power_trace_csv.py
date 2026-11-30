#!/usr/bin/env python3
import csv
import threading
import time
from datetime import datetime

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32


class PowerLoggerNode(Node):
    def __init__(self, csv_path: str):
        super().__init__("power_logger_node")

        self.lock = threading.Lock()

        # Dernières mesures reçues depuis les topics Arduino
        self.i1 = 0.0
        self.i2 = 0.0
        self.i3 = 0.0
        self.i4 = 0.0

        # Énergie cumulée en watt-heures (Wh)
        self.energy_wh = 0.0
        self.last_sample_time = None
        self.start_time = time.time()

        # Ouverture du fichier CSV et écriture de l'en-tête
        self.csv_path = csv_path
        self.csv_file = open(self.csv_path, mode="w", newline="", encoding="utf-8")
        self.csv_writer = csv.writer(self.csv_file)
        self.csv_writer.writerow([
            "elapsed_s",
            "voltage_v_i3",
            "current_a_i1",
            "i2_raw",
            "i4_raw",
            "power_w",
            "energy_wh",
        ])
        self.csv_file.flush()
        self.get_logger().info(f"Enregistrement CSV actif : {self.csv_path}")

        # Abonnements aux 4 topics Arduino
        self.sub_i1 = self.create_subscription(
            Float32, "arduino/i1", lambda msg: self.listener_callback(msg, 1), 10
        )
        self.sub_i2 = self.create_subscription(
            Float32, "arduino/i2", lambda msg: self.listener_callback(msg, 2), 10
        )
        self.sub_i3 = self.create_subscription(
            Float32, "arduino/i3", lambda msg: self.listener_callback(msg, 3), 10
        )
        self.sub_i4 = self.create_subscription(
            Float32, "arduino/i4", lambda msg: self.listener_callback(msg, 4), 10
        )

    def listener_callback(self, msg: Float32, index: int):
        with self.lock:
            val = float(msg.data)
            if index == 1:
                self.i1 = val
            elif index == 2:
                self.i2 = val
            elif index == 3:
                self.i3 = val
            elif index == 4:
                self.i4 = val

            # Calcul et écriture CSV dès réception de i1 ou i3
            if index in (1, 3):
                now = time.time()
                t = now - self.start_time

                # Selon votre script : tension sur i3 et courant sur i1
                voltage_v = self.i3
                current_a = self.i1
                power_w = voltage_v * current_a

                if self.last_sample_time is not None:
                    dt_hours = (now - self.last_sample_time) / 3600.0
                    self.energy_wh += power_w * dt_hours
                self.last_sample_time = now

                self.csv_writer.writerow([
                    round(t, 4),
                    round(voltage_v, 4),
                    round(current_a, 4),
                    self.i2,
                    self.i4,
                    round(power_w, 4),
                    round(self.energy_wh, 6),
                ])

    def flush_csv(self):
        with self.lock:
            if hasattr(self, "csv_file") and self.csv_file and not self.csv_file.closed:
                self.csv_file.flush()

    def close_resources(self):
        with self.lock:
            if hasattr(self, "csv_file") and self.csv_file and not self.csv_file.closed:
                self.csv_file.flush()
                self.csv_file.close()


def main(args=None):
    rclpy.init(args=args)

    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = f"power_log_{timestamp_str}.csv"
    node = PowerLoggerNode(csv_path)

    # Flush périodique léger (toutes les 2 s) pour réduire les écritures disque
    flush_timer = node.create_timer(2.0, node.flush_csv)

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        flush_timer.cancel()
        node.close_resources()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()  