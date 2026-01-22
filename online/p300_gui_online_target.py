import time
import glob
import tkinter as tk
from tkinter import Button, StringVar, Tk, ttk, messagebox
from PIL import Image, ImageTk
import os
import random
from pylsl import StreamInfo, StreamOutlet, local_clock, IRREGULAR_RATE
import csv
import json
from datetime import datetime

# ==============================================================================
#  CONFIGURATION & PATHS
# ==============================================================================

STOP_SIGNAL_FILE = "stop_recording.flag" 

# 1. Get the directory where this script is running (P300_SHA/online)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# 2. Get the project root (P300_SHA) by going up one level
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

# 3. Define the images directory (P300_SHA/utils/images)
IMAGES_DIR = os.path.join(PROJECT_ROOT, 'utils', 'images')

# 4. Define the specific paths requested
ICONS_PATH_PATTERN = os.path.join(IMAGES_DIR, 'flash_icons', '*.png')
SPECIAL_FLASH_IMAGE_PATH = os.path.join(IMAGES_DIR, 'flash_images', 'einstein.jpg')

# ==============================================================================

class P300GridWindow:
    def __init__(self, root, workQueue = None):
        self.root = root
        self.root.title("P300 Grid Interface - Online Target")
        self.root.geometry("800x800")
        self.root.configure(bg='black')

        self.workQueue = workQueue

        # Image parameters
        self.cell_size = 200 
        
        # Flashing and experiment parameters
        self.lsl_marker_streamname = 'marker_stream'
        self.lsl_image_streamname = 'image_stream'
        
        # Training run parameters
        self.num_targets = 9
        self.current_target_num = 0
        self.num_trials = 1
        self.current_trial_num = 0

        # Commands for SHA (9 total)
        self.all_poss_commands = sorted(["light on", "light off", "music on", "music off", "news", "tv off", "weather", "stop", "timer"])

        # Experiment Variables
        self.usable_images = []     
        self.grid_widgets = []      
        self.grid_image_refs = []   
        self.special_flash_img = None 
        
        self.flash_sequence = []
        self.sequence_number = 0
        self.lsl_marker_output = None
        self.lsl_image_output = None
        
        # Timing parameters (in milliseconds)
        self.flash_on_duration = 100   
        self.flash_isi = 75            
        self.flash_sequence_delay = 3000 
        self.trail_delay = 60000 
        
        self.running = 0 

        # Target tracking (internal only - NOT shown to user)
        self.target_indices = set()
        self.current_target_index = 0

        # Data logging
        self.log_data = []
        self.session_start_time = datetime.now().strftime('%Y%m%d_%H%M%S')
        self.save_dir = os.path.join(PROJECT_ROOT, 'data', 'online')
        os.makedirs(self.save_dir, exist_ok=True)

        # Layout Setup
        self.setup_gui()
        
        # Open and process images
        self.open_images()

        # Create initial flash sequence
        self.create_flash_sequence() 

        # Create LSL outlets
        self.lsl_marker_output = self.create_lsl_marker_output()
        self.lsl_image_output = self.create_lsl_image_output()

    def setup_gui(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("Black.TFrame", background="black")
        
        main_frame = ttk.Frame(self.root, padding="20", style="Black.TFrame")
        main_frame.pack(expand=True, fill="both")
        self.target_label_text = StringVar()
        self.target_label = ttk.Label(
        main_frame,
        textvariable=self.target_label_text,
        background="black",
        foreground="green",
        font=('Arial', 24, 'bold'))
        self.target_label.pack(pady=20)

        self.title_label = ttk.Label(main_frame, text="P300 Grid Display - Random Flashing", 
                               background="black", foreground="white",
                               font=('Arial', 16, 'bold'))
        self.title_label.pack(pady=(0, 20))

        # NO TARGET LABEL - user doesn't see which is target

        self.grid_frame = ttk.Frame(main_frame, style="Black.TFrame")
        self.grid_frame.pack(expand=True)

        for i in range(9):
            row = i // 3
            col = i % 3
            canvas = tk.Canvas(self.grid_frame, width=self.cell_size, height=self.cell_size, 
                               bg="black", highlightthickness=1, highlightbackground="#333")
            canvas.grid(row=row, column=col, padx=5, pady=5)
            self.grid_widgets.append(canvas)
            self.grid_image_refs.append(None) 

        controls_frame = ttk.Frame(main_frame, style="Black.TFrame")
        controls_frame.pack(pady=20, fill="x")

        self.start_btn_text = StringVar()
        self.start_btn_text.set('Start')
        self.start_btn = Button(controls_frame, textvariable=self.start_btn_text, command=self.start)
        self.start_btn.pack(side="left", padx=10)

        self.pause_btn = Button(controls_frame, text='Pause', command=self.pause)
        self.pause_btn.pack(side="left", padx=10)
        self.pause_btn.configure(state='disabled')

        self.close_btn = Button(controls_frame, text='Close', command=self.on_close)
        self.close_btn.pack(side="right", padx=10)

        s = ttk.Style()
        s.configure("black.Horizontal.TProgressbar", background='blue')
        self.progress_bar = ttk.Progressbar(self.root, length=800, style='black.Horizontal.TProgressbar')
        self.progress_bar.pack(side="bottom", fill="x")

    def create_lsl_marker_output(self):
        info = StreamInfo(name=self.lsl_marker_streamname, type='Markers',
                          channel_count=1, channel_format='int8', nominal_srate=IRREGULAR_RATE,
                          source_id='marker_stream', handle=None)
        info.desc().append_child_value('flash_mode', 'P300_Grid')
        return StreamOutlet(info)
    
    def create_lsl_image_output(self):
        info = StreamInfo(name=self.lsl_image_streamname, type='Images',
                          channel_count=1, channel_format='int8', nominal_srate=IRREGULAR_RATE,
                          source_id='image_stream', handle=None)
        info.desc().append_child_value('flash_mode', 'P300_Grid')
        return StreamOutlet(info)

    def open_images(self):
        self.usable_images = []
        
        print(f"DEBUG: Looking for icons at: {ICONS_PATH_PATTERN}")
        
        # 1. Load the Grid Icons
        icon_files = sorted(glob.glob(ICONS_PATH_PATTERN))
        print(f"DEBUG: Found {len(icon_files)} icon files.")

        # Loop exactly 9 times (for the 9 commands)
        for i in range(len(self.all_poss_commands)):
            tk_img = None
            
            # If we have a file for this index, try to load it
            if i < len(icon_files):
                try:
                    image = Image.open(icon_files[i])
                    resized = image.resize((self.cell_size, self.cell_size), Image.BICUBIC)
                    tk_img = ImageTk.PhotoImage(resized)
                except Exception as e:
                    print(f"Error loading image {icon_files[i]}: {e}")

            # If file missing or load failed, create a placeholder
            if tk_img is None:
                print(f"Warning: Icon {i+1} missing or invalid. Using placeholder.")
                placeholder = Image.new("RGB", (self.cell_size, self.cell_size), (50, 50, 50))
                tk_img = ImageTk.PhotoImage(placeholder)
            
            self.usable_images.append(tk_img)
            self.update_grid_cell(i, tk_img)

        # 2. Load the Special Flash Image (Einstein)
        try:
            print(f"DEBUG: Looking for special flash image at: {SPECIAL_FLASH_IMAGE_PATH}")
            if os.path.exists(SPECIAL_FLASH_IMAGE_PATH):
                sp_img = Image.open(SPECIAL_FLASH_IMAGE_PATH)
                resized_sp = sp_img.resize((self.cell_size, self.cell_size), Image.BICUBIC)
                self.special_flash_img = ImageTk.PhotoImage(resized_sp)
                print("SUCCESS: Loaded special flash image (Einstein).")
            else:
                raise FileNotFoundError
        except Exception as e:
            print(f"ERROR: Special flash image not found at {SPECIAL_FLASH_IMAGE_PATH}")
            print("Using GREEN block fallback so you can see it working.")
            fallback = Image.new("RGB", (self.cell_size, self.cell_size), (0, 255, 0))
            self.special_flash_img = ImageTk.PhotoImage(fallback)

    def update_grid_cell(self, index, tk_image):
        canvas = self.grid_widgets[index]
        canvas.delete("all") 
        canvas.create_image(0, 0, anchor="nw", image=tk_image)
        self.grid_image_refs[index] = tk_image 

    def create_flash_sequence(self):
        """Create random sequence and internally select unique target"""
        self.flash_sequence = []
        for _ in range(30):
            seq = random.sample(range(len(self.all_poss_commands)), len(self.all_poss_commands))
            self.flash_sequence.extend(seq)

        # Internally select unique target (user never sees this)
        
        # Log to console only (not shown to user)
        print(f"[INTERNAL] Target {self.current_target_num + 1}: Icon {self.current_target_index} ({self.all_poss_commands[self.current_target_index]})")

    def start(self):
        self.running = 1

    # Pick ONE target
        self.current_target_index = random.randrange(len(self.all_poss_commands))
        target_name = self.all_poss_commands[self.current_target_index]

    # SHOW target to user
        self.target_label_text.set(f"Focus on: {target_name}")

        self.title_label.pack_forget()
        self.start_btn.configure(state='disabled')
        self.pause_btn.configure(state='normal')

    # Give user time to focus
        self.root.after(3000, self.flash_stimulus_on)

    def pause(self):
        self.running = 0
        self.start_btn_text.set('Resume')
        self.start_btn.configure(state='normal')
        self.pause_btn.configure(state='disabled')

    def on_close(self): 
        try:
            with open(STOP_SIGNAL_FILE, 'w') as f:
                pass 
        except Exception as e:
            print(f"Error creating signal file: {e}")
        self.running = 0
        self.root.quit()

    def flash_stimulus_on(self):
        if self.running == 0:
            return

        # Check stop signal
        if os.path.exists(STOP_SIGNAL_FILE):
            self.pause()
            return
            
        if self.sequence_number < len(self.flash_sequence):
            idx = self.flash_sequence[self.sequence_number]
            
            # Show the SPECIAL FLASH IMAGE (Einstein)
            self.update_grid_cell(idx, self.special_flash_img)
            
            # Internally check if this is a target flash
            is_target = (idx == self.current_target_index)
            marker_code = 2 if is_target else 1
            
            timestamp = local_clock()
            self.lsl_marker_output.push_sample([marker_code], timestamp)
            self.lsl_image_output.push_sample([idx], timestamp)

            # Log the event (MATCH OFFLINE FORMAT)
            self.log_data.append({
                'timestamps': timestamp,
                'Marker': marker_code,
                'Image': idx,
                'TargetIndex': self.current_target_index,
                'TargetCommand': self.all_poss_commands[self.current_target_index],
                'Trial': self.current_trial_num,
                'Sequence': self.current_target_num,
            })
            
            self.root.after(self.flash_on_duration, lambda: self.flash_stimulus_off(idx))
            
        else:
            self.handle_end_of_sequence()

    def flash_stimulus_off(self, idx):
        if self.running == 0:
            return

        # Revert to the standard icon
        self.update_grid_cell(idx, self.usable_images[idx])
        self.sequence_number += 1
        self.root.after(self.flash_isi, self.flash_stimulus_on)

    def handle_end_of_sequence(self):
        print(f"Sequence {self.current_target_num + 1}/{self.num_targets} completed.")
        print(f"[INTERNAL] Target was: {self.all_poss_commands[self.current_target_index]}")
        self.lsl_marker_output.push_sample([99], local_clock()) 
        
        self.current_target_num += 1

        # Save after each sequence
        self.save_data()

        if self.current_target_num < self.num_targets:
            # Start next sequence
            print(f"Starting sequence {self.current_target_num + 1}/{self.num_targets}...")
            self.create_flash_sequence() 
            self.sequence_number = 0
            self.root.after(self.flash_sequence_delay, self.flash_stimulus_on)
        else:
            # All sequences completed
            if self.current_trial_num < self.num_trials - 1:
                self.current_trial_num += 1
                self.target_indices = set()  # Reset for new trial
                self.current_target_num = 0
                print(f"Trial {self.current_trial_num}/{self.num_trials} completed.")
                print(f"Starting trial {self.current_trial_num + 1}/{self.num_trials}...")
                self.create_flash_sequence()
                self.sequence_number = 0
                self.root.after(self.trail_delay, self.flash_stimulus_on)
            else:
                print("All trials completed!")
                self.save_data(final=True)
                messagebox.showinfo("Experiment Complete", "All trials completed.")
                self.pause()
                self.start_btn.configure(state='disabled')

    def save_data(self, final=False):
        """Save log_data to CSV and metadata to JSON."""
        if not self.log_data:
            return
        base_filename = f"online_target_{self.session_start_time}"
        csv_path = os.path.join(self.save_dir, base_filename + ".csv")
        meta_path = os.path.join(self.save_dir, base_filename + ".json")

        # Save CSV
        fieldnames = ['timestamps', 'Marker', 'Image', 'TargetIndex', 'TargetCommand', 'Trial', 'Sequence']
        with open(csv_path, 'w', newline='') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.log_data)

        # Save metadata JSON
        meta = {
            'session_start_time': self.session_start_time,
            'num_targets': self.num_targets,
            'num_trials': self.num_trials,
            'commands': self.all_poss_commands,
            'flash_on_duration': self.flash_on_duration,
            'flash_isi': self.flash_isi,
            'flash_sequence_delay': self.flash_sequence_delay,
            'trail_delay': self.trail_delay,
            'final': final
        }
        with open(meta_path, 'w') as metafile:
            json.dump(meta, metafile, indent=2)

if __name__ == "__main__":
    root = Tk()
    main_window = P300GridWindow(root)
    root.mainloop()