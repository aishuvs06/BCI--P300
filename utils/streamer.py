import time
import numpy as np
import pandas as pd
from pylsl import StreamInfo, StreamOutlet

# Path to the local CSV file
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / "utils" / "data"

data_path = DATA_DIR / 'sit_cb0.csv'

# Load data from CSV file
print(f"Loading EEG data from {data_path}...")
df = pd.read_csv(data_path)

# Select only 4 channels to stream (you can modify this list to choose different channels)
selected_channels = ['Pz', 'Cz', 'P3', 'P4']
n_channels = len(selected_channels)
# Verify selected channels exist in the CSV
for ch in selected_channels:
    if ch not in df.columns:
        raise ValueError(f"Channel {ch} not found in CSV. Available channels: {list(df.columns)}")

# Extract only the selected channels from the dataframe
eeg_data = df[selected_channels].to_numpy().T  # Transpose to get channels as rows

# Set sampling rate
sampling_rate = 250  # Hz

# Create LSL stream info and outlet
info = StreamInfo('EEG', 'ExG', n_channels, sampling_rate, 'float32', 'myuid12345')
chns = info.desc().append_child("channels")
for ch in selected_channels:
    chns.append_child("channel").append_child_value("label", ch)
outlet = StreamOutlet(info)

print(f"Now streaming {n_channels}-ch EEG data to LSL at {sampling_rate} Hz...")
print(f"Selected channels: {selected_channels}")

# Stream data
data_length = eeg_data.shape[1]
sample_idx = 0

try:
    while True:
        # Take one sample from each selected channel and push it
        sample = eeg_data[:, sample_idx % data_length].astype(np.float32)
        outlet.push_sample(sample)

        # Move to the next sample
        sample_idx += 1

        # Sleep to maintain the correct sampling rate
        time.sleep(1.0 / sampling_rate)

except KeyboardInterrupt:
    print("Streaming stopped.")