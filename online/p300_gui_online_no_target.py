import os
import glob
import random
import tkinter as tk
from tkinter import ttk, Button, StringVar, Tk
from PIL import Image, ImageTk
from pylsl import StreamInfo, StreamOutlet, local_clock, IRREGULAR_RATE

# =========================
# PATH CONFIG
# =========================
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

IMAGES_DIR = os.path.join(PROJECT_ROOT, "utils", "images")
ICONS_PATH = os.path.join(IMAGES_DIR, "flash_icons", "*.png")
SPECIAL_FLASH_IMAGE_PATH = os.path.join(IMAGES_DIR, "flash_images", "einstein.jpg")

# =========================
# MAIN CLASS
# =========================
class P300GridWindowOnlineNoTarget:
    def __init__(self, root, workQueue=None):
        self.root = root
        self.workQueue = workQueue

        self.root.title("P300 Online No-Target")
        self.root.geometry("800x850")
        self.root.configure(bg="black")

        # Grid config
        self.cell_size = 200
        self.commands = sorted([
            "light on", "light off", "music on", "music off",
            "news", "tv off", "weather", "stop", "timer"
        ])

        # Timing (ms)
        self.flash_on_duration = 100
        self.flash_isi = 75
        self.sequence_delay = 1000

        self.running = False
        self.sequence_number = 0
        self.flash_sequence = []

        # GUI containers
        self.grid_widgets = []
        self.grid_image_refs = []
        self.usable_images = []
        self.special_flash_img = None

        # Setup
        self.setup_gui()
        self.load_images()
        self.create_flash_sequence()
        self.create_lsl_streams()

    # =========================
    # GUI
    # =========================
    def setup_gui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Black.TFrame", background="black")

        frame = ttk.Frame(self.root, padding=20, style="Black.TFrame")
        frame.pack(expand=True, fill="both")

        title = ttk.Label(
            frame, text="P300 ONLINE (NO TARGET)",
            foreground="white", background="black",
            font=("Arial", 18, "bold")
        )
        title.pack(pady=10)

        self.grid_frame = ttk.Frame(frame, style="Black.TFrame")
        self.grid_frame.pack()

        for i in range(9):
            r, c = divmod(i, 3)
            canvas = tk.Canvas(
                self.grid_frame,
                width=self.cell_size,
                height=self.cell_size,
                bg="black",
                highlightthickness=1,
                highlightbackground="#333"
            )
            canvas.grid(row=r, column=c, padx=5, pady=5)
            self.grid_widgets.append(canvas)
            self.grid_image_refs.append(None)

        controls = ttk.Frame(frame, style="Black.TFrame")
        controls.pack(pady=15, fill="x")

        self.start_btn = Button(controls, text="Start", command=self.start)
        self.start_btn.pack(side="left", padx=10)

        self.pause_btn = Button(controls, text="Pause", command=self.pause, state="disabled")
        self.pause_btn.pack(side="left", padx=10)

        self.close_btn = Button(controls, text="Close", command=self.root.quit)
        self.close_btn.pack(side="right", padx=10)

        self.output = tk.Text(self.root, height=1, width=20, font=("Courier", 32))
        self.output.pack(pady=10)

    # =========================
    # LSL
    # =========================
    def create_lsl_streams(self):
        marker_info = StreamInfo(
            name="marker_stream",
            type="Markers",
            channel_count=1,
            channel_format="int8",
            nominal_srate=IRREGULAR_RATE,
            source_id="p300_marker"
        )
        self.marker_out = StreamOutlet(marker_info)

        image_info = StreamInfo(
            name="image_stream",
            type="Images",
            channel_count=1,
            channel_format="int8",
            nominal_srate=IRREGULAR_RATE,
            source_id="p300_image"
        )
        self.image_out = StreamOutlet(image_info)

    # =========================
    # IMAGE LOADING
    # =========================
    def load_images(self):
        icons = sorted(glob.glob(ICONS_PATH))

        for i in range(9):
            try:
                img = Image.open(icons[i])
                img = img.resize((self.cell_size, self.cell_size))
            except:
                img = Image.new("RGB", (self.cell_size, self.cell_size), (50, 50, 50))

            tk_img = ImageTk.PhotoImage(img)
            self.usable_images.append(tk_img)
            self.update_cell(i, tk_img)

        try:
            sp = Image.open(SPECIAL_FLASH_IMAGE_PATH)
            sp = sp.resize((self.cell_size, self.cell_size))
        except:
            sp = Image.new("RGB", (self.cell_size, self.cell_size), (0, 255, 0))

        self.special_flash_img = ImageTk.PhotoImage(sp)

    # =========================
    # FLASH LOGIC
    # =========================
    def create_flash_sequence(self):
        self.flash_sequence = []
        for _ in range(30):
            self.flash_sequence.extend(random.sample(range(9), 9))

    def start(self):
        self.running = True
        self.start_btn.config(state="disabled")
        self.pause_btn.config(state="normal")
        self.sequence_number = 0
        self.root.after(self.sequence_delay, self.flash_on)

    def pause(self):
        self.running = False
        self.start_btn.config(state="normal")
        self.pause_btn.config(state="disabled")

    def flash_on(self):
        if not self.running:
            return

        if self.sequence_number >= len(self.flash_sequence):
            self.end_sequence()
            return

        idx = self.flash_sequence[self.sequence_number]

        self.update_cell(idx, self.special_flash_img)

        # ONLINE NO-TARGET MARKER
        self.marker_out.push_sample([1], local_clock())
        self.image_out.push_sample([idx], local_clock())

        self.root.after(self.flash_on_duration, lambda: self.flash_off(idx))

    def flash_off(self, idx):
        self.update_cell(idx, self.usable_images[idx])
        self.sequence_number += 1
        self.root.after(self.flash_isi, self.flash_on)

    def end_sequence(self):
        self.marker_out.push_sample([99], local_clock())

        if self.workQueue and not self.workQueue.empty():
            pred = self.workQueue.get()
            self.output.delete("1.0", "end")
            self.output.insert("end", self.commands[pred])

        self.create_flash_sequence()
        self.sequence_number = 0
        self.root.after(self.sequence_delay, self.flash_on)

    # =========================
    # UTILS
    # =========================
    def update_cell(self, idx, img):
        canvas = self.grid_widgets[idx]
        canvas.delete("all")
        canvas.create_image(0, 0, anchor="nw", image=img)
        self.grid_image_refs[idx] = img

# =========================
# RUN
# =========================
if __name__ == "__main__":
    root = Tk()
    app = P300GridWindowOnlineNoTarget(root)
    root.mainloop()

P300GridWindow = P300GridWindowOnlineNoTarget
