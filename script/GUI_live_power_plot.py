#!/usr/bin/env python3
import csv
import os
import threading
import time
from collections import deque
from datetime import datetime

import matplotlib.animation as animation
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32

# Total power thresholds (Watts) and their matching tier images
THRESHOLD_CONF = [
    (9.0, "images/palier_1.png", "Palier 1 : Repos / Très faible"),
    (10.0, "images/palier_2.png", "Palier 2 : Faible"),
    (11.0, "images/palier_3.png", "Palier 3 : Modéré"),
    (12.0, "images/palier_4.png", "Palier 4 : Élevé"),
    (float("inf"), "images/palier_5.png", "Palier 5 : Critique / Max"),
]


def get_tier_index(total_power: float) -> int:
    # Pick the first tier whose limit is at or above total_power
    for idx, (max_val, _, _) in enumerate(THRESHOLD_CONF):
        if total_power <= max_val:
            return idx
    return len(THRESHOLD_CONF) - 1


class PowerPlotterNode(Node):
    def __init__(self, csv_path: str):
        super().__init__("power_plotter_node")

        # Protects shared readings and lists between the ROS thread and plot thread
        self.lock = threading.Lock()

        # Latest values coming in from the Arduino topics
        self.i1 = 0.0
        self.i2 = 0.0
        self.i3 = 0.0
        self.i4 = 0.0

        # Running energy total in watt-hours (Wh)
        self.energy_wh = 0.0
        self.last_sample_time = None

        # Keep the last 100 samples for the live chart
        self.max_len = 100
        self.timestamps = deque(maxlen=self.max_len)
        self.data_voltage = deque(maxlen=self.max_len)
        self.data_current = deque(maxlen=self.max_len)
        self.data_power = deque(maxlen=self.max_len)
        self.data_wh = deque(maxlen=self.max_len)

        self.start_time = time.time()

        # Open a new CSV file right away and write the header row
        self.csv_path = csv_path
        self.csv_file = open(self.csv_path, mode="w", newline="", encoding="utf-8")
        self.csv_writer = csv.writer(self.csv_file)
        self.csv_writer.writerow([
            "elapsed_s",
            "voltage_v_i1",
            "current_a_i3",
            "i2_raw",
            "i4_raw",
            "power_w",
            "energy_wh",
        ])
        self.csv_file.flush()
        self.get_logger().info(f"Enregistrement CSV actif : {self.csv_path}")

        # Subscribe to the four Arduino sensor topics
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

    def listener_callback(self, msg, index):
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

            # Log and compute power/energy whenever i1 or i3 updates
            if index in (1, 3):
                now = time.time()
                t = now - self.start_time

                # Note: voltage uses i3 and current uses i1 here
                voltage_v = self.i3
                current_a = self.i1
                power_w = voltage_v * current_a

                # Add power * time elapsed (in hours) to cumulative energy
                if self.last_sample_time is not None:
                    dt_hours = (now - self.last_sample_time) / 3600.0
                    self.energy_wh += power_w * dt_hours
                self.last_sample_time = now

                # Save sample to the rolling history buffers
                self.timestamps.append(t)
                self.data_voltage.append(voltage_v)
                self.data_current.append(current_a)
                self.data_power.append(power_w)
                self.data_wh.append(self.energy_wh)

                # Write row and flush so data isn't lost if the script stops
                self.csv_writer.writerow([
                    round(t, 4),
                    round(voltage_v, 4),
                    round(current_a, 4),
                    self.i2,
                    self.i4,
                    round(power_w, 4),
                    round(self.energy_wh, 6),
                ])
                self.csv_file.flush()

    def close_resources(self):
        # Flush and close the CSV file cleanly on exit
        with self.lock:
            if hasattr(self, "csv_file") and self.csv_file and not self.csv_file.closed:
                self.csv_file.flush()
                self.csv_file.close()


def load_tier_images():
    """Load the five tier images once at startup."""
    loaded = []
    for max_val, path, label in THRESHOLD_CONF:
        if os.path.exists(path):
            img = mpimg.imread(path)
        else:
            img = None
        loaded.append((img, label, max_val))
    return loaded


def main(args=None):
    rclpy.init(args=args)

    # Create a timestamped log file in the current folder
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = f"power_log_{timestamp_str}.csv"
    node = PowerPlotterNode(csv_path)

    # Run ROS 2 in a background thread so Matplotlib can own the main thread
    ros_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    ros_thread.start()

    tier_images = load_tier_images()
    current_tier = None

    # Set up a two-panel window: live line graph on the left, tier image on the right
    fig, (ax_plot, ax_img) = plt.subplots(
        1, 2, figsize=(14, 6), gridspec_kw={"width_ratios": [2.5, 1]}
    )
    ax_img.axis("off")

    # Top banner showing total energy and latest power reading
    energy_banner = fig.suptitle(
        "Énergie totale : 0.0000 Wh   |   Puissance instantanée : 0.00 W (0.00 V × 0.00 A)",
        fontsize=13,
        fontweight="bold",
        color="#1f2937",
    )

    def update_plot(frame):
        nonlocal current_tier

        # mutex to lock between the display thread and ros2 thread
        with node.lock:
            if len(node.timestamps) == 0:
                return
            ts = list(node.timestamps)
            volts = list(node.data_voltage)
            amps = list(node.data_current)
            powers = list(node.data_power)
            current_wh = node.energy_wh

        latest_v = volts[-1]
        latest_a = amps[-1]
        latest_p = powers[-1]

        energy_banner.set_text(
            f"Énergie totale : {current_wh:.4f} Wh   |   "
            f"Puissance : {latest_p:.2f} W ({latest_v:.2f} V × {latest_a:.2f} A)"
        )

        # Redraw the live curves
        ax_plot.clear()
        ax_plot.plot(ts, powers, label="Puissance P = i1×i3 (W)", color="purple", linewidth=2.5)
        ax_plot.plot(ts, volts, label="Tension i1 (V)", color="red", linestyle="--", alpha=0.8)
        ax_plot.plot(ts, amps, label="Courant i3 (A)", color="blue", linestyle=":", alpha=0.8)
        ax_plot.set_title("Suivi en direct : Puissance (W), Tension (V) et Courant (A)")
        ax_plot.set_xlabel("Temps (secondes)")
        ax_plot.set_ylabel("Valeur (W / V / A)")
        ax_plot.legend(loc="upper left")
        ax_plot.grid(True)

        # Only redraw the image when needed (Gemini told us this to optimize)
        new_tier = get_tier_index(latest_p)

        if new_tier != current_tier:
            current_tier = new_tier
            img, label, _ = tier_images[current_tier]

            ax_img.clear()
            ax_img.axis("off")
            ax_img.set_title(f"{label}\nPuissance : {latest_p:.2f} W | {current_wh:.4f} Wh")

            if img is not None:
                ax_img.imshow(img)
            else:
                # Show a fallback box if the image file is missing
                ax_img.text(
                    0.5,
                    0.5,
                    f"Image introuvable :\n{THRESHOLD_CONF[current_tier][1]}\n\n{label}",
                    ha="center",
                    va="center",
                    fontsize=11,
                    bbox=dict(boxstyle="round", facecolor="#ffe6e6", edgecolor="red"),
                )
        else:
            _, label, _ = tier_images[current_tier]
            ax_img.set_title(f"{label}\nPuissance : {latest_p:.2f} W | {current_wh:.4f} Wh")

    # Refresh the UI every 200 ms
    ani = animation.FuncAnimation(fig, update_plot, interval=200)

    try:
        plt.tight_layout(rect=[0, 0, 1, 0.94])
        plt.show()
    except KeyboardInterrupt:
        pass
    finally:
        # Clean up the CSV file and ROS node when closing the window
        node.close_resources()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()