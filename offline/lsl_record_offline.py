import logging
import sys
from optparse import OptionParser
from pathlib import Path
from time import time, strftime, gmtime

import numpy as np
import pandas as pd

from pylsl import StreamInlet, resolve_byprop

# DEFAULT_DATA_DIR = Path("offline/data")
PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_DATA_DIR = PROJECT_ROOT / "resources" / "data" / "offline"
DEFAULT_FILENAME_TEMPLATE = "P300_OFFLINE_{timestamp}.csv"
STOP_SIGNAL_FILENAME = "stop_recording.flag"

EEG_STREAM_TYPE = 'ExG'
MARKER_STREAM_ID = 'marker_stream' # Used as 'source_id' for marker stream
IMAGES_STREAM_ID = 'image_stream' # Used as 'source_id' for images id stream

CHANNEL_NAMES = ['Pz', 'Cz', 'P3', 'P4']

LSL_RESOLVE_TIMEOUT_S = 2.0
PULL_CHUNK_TIMEOUT_S = 1.0  # For EEG data pull_chunk
PULL_SAMPLE_TIMEOUT_MARKER_S = 0.0 # For marker/image index data pull_sample (non-blocking)
PULL_SAMPLE_TIMEOUT_IMAGE_S = 0.0 # For image index data pull_sample (non-blocking)

# max_chunklen for StreamInlet, affects buffering; max_samples for pull_chunk, affects samples per pull
INLET_MAX_CHUNKLEN_EEG = 12
PULL_CHUNK_MAX_SAMPLES_EEG = 12

# --- Setup Logging ---
logging.basicConfig(stream=sys.stdout, level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def generate_default_filename() -> Path:
    """Generates a default filename for the recording."""
    timestamp_str = strftime("%Y-%m-%d-%H.%M.%S", gmtime())
    filename = DEFAULT_FILENAME_TEMPLATE.format(timestamp=timestamp_str)
    return DEFAULT_DATA_DIR / filename


def parse_arguments():
    """Parses command-line arguments."""
    default_fname = generate_default_filename()
    parser = OptionParser()
    parser.add_option("-d", "--duration",
                      dest="duration", type='int', default=2000, # Default duration in seconds
                      help="Duration of the recording in seconds. Default: %default")
    parser.add_option("-f", "--filename",
                      dest="filename", type='str', default=str(default_fname),
                      help="Name of the recording file. Default: %default")
    (options, args) = parser.parse_args()
    return options


def setup_lsl_inlets(eeg_stream_type: str, marker_stream_id: str, image_stream_id: str,
                       resolve_timeout: float, max_chunklen_eeg: int):
    """
    Resolves and initializes LSL inlets for EEG, Marker and Image streams.
    Returns (eeg_inlet, marker_inlet, image_inlet, eeg_time_correction, marker_time_correction, image_time_correction).
    marker_inlet, image_inlet, and their time corrections can be None if not found.
    """

    # Set up EEG inlet
    logger.info(f"Looking for an ExG stream (type='{eeg_stream_type}')...")
    eeg_streams = resolve_byprop('type', eeg_stream_type, timeout=resolve_timeout)
    if not eeg_streams:
        logger.error("Cannot find ExG stream.")
        raise RuntimeError("Cannot find ExG stream")
    
    eeg_inlet = StreamInlet(eeg_streams[0], max_chunklen=max_chunklen_eeg)
    eeg_time_correction = eeg_inlet.time_correction()
    logger.info(f"ExG stream found. Time correction: {eeg_time_correction:.4f}s")

    # Set up Marker inlet
    logger.info(f"Looking for a Markers stream (source_id='{marker_stream_id}')...")
    marker_streams = resolve_byprop('source_id', marker_stream_id, timeout=resolve_timeout)
    marker_inlet = None
    marker_time_correction = None
    if marker_streams:
        marker_inlet = StreamInlet(marker_streams[0])
        marker_time_correction = marker_inlet.time_correction()
        logger.info(f"Markers stream found. Time correction: {marker_time_correction:.4f}s")
    else:
        logger.warning("Cannot find Markers stream. Proceeding without markers.")

    # Set up Image inlet
    logger.info(f"Looking for an Image stream (source_id='{image_stream_id}')...")
    image_streams = resolve_byprop('source_id', image_stream_id, timeout=resolve_timeout)
    image_inlet = None
    image_time_correction = None
    if image_streams:
        image_inlet = StreamInlet(image_streams[0])
        image_time_correction = image_inlet.time_correction()
        logger.info(f"Image stream found. Time correction: {image_time_correction:.4f}s")
    else:
        logger.warning("Cannot find Image stream. Proceeding without image indices.")

    return eeg_inlet, marker_inlet, image_inlet, eeg_time_correction


def get_stream_info(inlet: StreamInlet):
    """Extracts stream information: sampling rate and channel count."""
    info = inlet.info()
    srate = info.nominal_srate()
    n_channels = info.channel_count()
    logger.debug(f"Stream info retrieved: srate={srate}, n_channels={n_channels}")

    # Use explicit channel names from constants
    ch_names = CHANNEL_NAMES.copy()
    
    if len(ch_names) != n_channels:
        logger.warning(f"Mismatch between channel count ({n_channels}) and extracted channel names ({len(ch_names)}). Using generic names if necessary.")
        # Fallback if names are not properly fetched or less than n_channels
        if not ch_names or len(ch_names) < n_channels :
             ch_names = [f"Ch{i+1}" for i in range(n_channels)]


    logger.info(f"Stream: {info.name()} ({info.type()})")
    logger.info(f"Sampling rate: {srate:.2f} Hz")
    logger.info(f"Number of channels: {n_channels}")
    logger.info(f"Channel names: {ch_names}")
    return srate, n_channels, ch_names


def record_data(duration_s: int, eeg_inlet: StreamInlet, marker_inlet: StreamInlet | None, image_inlet: StreamInlet | None,
                  stop_signal_file: Path, max_samples_eeg: int):
    """
    Records data from EEG and Marker streams for a given duration or until a stop signal is detected.
    Returns (list of eeg_data_chunks, list of eeg_timestamps, list of markers_with_timestamps).
    """
    raw_eeg_data = []
    raw_eeg_timestamps = []
    raw_markers = []
    raw_images_indices = []

    start_time = time()
    logger.info(f"Starting recording at {strftime('%Y-%m-%d %H:%M:%S', gmtime(start_time))} (local time: {time()}) for {duration_s} seconds.")
    
    try:
        while (time() - start_time) < duration_s and not stop_signal_file.exists():
            # Pull EEG data
            eeg_chunk, eeg_timestamps_chunk = eeg_inlet.pull_chunk(
                timeout=PULL_CHUNK_TIMEOUT_S,
                max_samples=max_samples_eeg
            )
            if eeg_timestamps_chunk:
                raw_eeg_data.append(eeg_chunk)
                raw_eeg_timestamps.extend(eeg_timestamps_chunk)

            # Pull Marker data
            if marker_inlet:
                marker_sample, marker_timestamp = marker_inlet.pull_sample(timeout=PULL_SAMPLE_TIMEOUT_MARKER_S)
                if marker_sample is not None:
                    raw_markers.append((marker_sample, marker_timestamp)) # Store as tuple (sample, timestamp)
                    logger.debug(f"Marker received: {marker_sample} at {marker_timestamp:.3f}")

            # Pull Image Index data
            if image_inlet:
                image_sample, image_timestamp = image_inlet.pull_sample(timeout=PULL_SAMPLE_TIMEOUT_IMAGE_S)
                if image_sample is not None:
                    raw_images_indices.append((image_sample, image_timestamp)) # Store as tuple (sample, timestamp)
                    logger.debug(f"Image index received: {image_sample} at {image_timestamp:.3f}")

            
    except KeyboardInterrupt:
        logger.info("Recording interrupted by user (KeyboardInterrupt).")
    except Exception as e:
        logger.error(f"An error occurred during recording: {e}", exc_info=True)
    finally:
        if stop_signal_file.exists():
            logger.info(f"Recording stopped by signal file: {stop_signal_file}")
        
        end_time = time()
        actual_duration = end_time - start_time
        logger.info(f"Recording finished. Actual duration: {actual_duration:.2f} seconds.")

    return raw_eeg_data, raw_eeg_timestamps, raw_markers, raw_images_indices


def process_and_save_data(
    raw_eeg_data: list,
    raw_eeg_timestamps: list,
    raw_markers: list,
    raw_images_indices: list,
    channel_names: list[str],
    output_filepath: Path,
    # dejitter_timestamps: bool = False # Parameter if dejittering is to be made an option
):
    """Processes the collected data and saves it to a CSV file."""
    if not raw_eeg_data or not raw_eeg_timestamps:
        logger.warning("No EEG data recorded. Skipping processing and saving.")
        return

    logger.info(f"Processing {len(raw_eeg_timestamps)} EEG samples, {len(raw_markers)} markers, and {len(raw_images_indices)} image indices.")

    # Concatenate EEG data chunks
    processed_eeg_data = np.concatenate(raw_eeg_data, axis=0)
    processed_eeg_timestamps = np.array(raw_eeg_timestamps)

    # Dejittering (requires sklearn)
    # if dejitter_timestamps:
    #     logger.info("Applying timestamp dejittering...")
    #     # from sklearn.linear_model import LinearRegression # Requires sklearn
    #     y = processed_eeg_timestamps
    #     X = np.atleast_2d(np.arange(0, len(y))).T
    #     lr = LinearRegression()
    #     lr.fit(X, y)
    #     processed_eeg_timestamps = lr.predict(X)
    #     logger.info("Timestamp dejittering complete.")

    # Create DataFrame for EEG data
    if len(channel_names) != processed_eeg_data.shape[1]:
        logger.warning(
            f"Mismatch between provided channel names count ({len(channel_names)}) "
            f"and data channel count ({processed_eeg_data.shape[1]}). "
            f"Using generic channel names: Ch1, Ch2, ..."
        )
        columns = ['timestamps'] + [f'Ch{i+1}' for i in range(processed_eeg_data.shape[1])]
    else:
        columns = ['timestamps'] + channel_names
        
    df_res = np.c_[processed_eeg_timestamps, processed_eeg_data]
    data_df = pd.DataFrame(data=df_res, columns=columns)
    data_df['Marker'] = 0  # Initialize Marker column

    # Process and align markers
    if raw_markers:
        logger.info("Processing markers...")
        markers_processed_count = 0
        for marker_sample, marker_timestamp in raw_markers:
            if marker_sample is None: # Should not happen if pull_sample returned non-None
                continue
            # Find the closest EEG timestamp index for the marker
            # marker_timestamp already includes LSL time correction if marker_inlet.time_correction() was applied by LSL
            # or if we manually add marker_time_correction (but pylsl usually handles this for pull_sample timestamps)
            idx = np.argmin(np.abs(marker_timestamp - processed_eeg_timestamps))
            
            # Ensure marker_sample is a list/tuple and take the first element
            marker_value = marker_sample[0] if isinstance(marker_sample, (list, tuple)) else marker_sample
            # print("marker_value:", marker_value)
            
            data_df.loc[idx, 'Marker'] = marker_value
            markers_processed_count += 1
        logger.info(f"Aligned {markers_processed_count} markers to EEG data.")
    else:
        logger.info("No markers to process.")


    # Process and align image indices
    if raw_images_indices:
        logger.info("Processing image indices...")
        images_processed_count = 0
        for image_sample, image_timestamp in raw_images_indices:
            if image_sample is None:  # Should not happen if pull_sample returned non-None
                continue
            # Find the closest EEG timestamp index for the image
            idx = np.argmin(np.abs(image_timestamp - processed_eeg_timestamps))

            # Ensure image_sample is a list/tuple and take the first element
            image_value = image_sample[0] if isinstance(image_sample, (list, tuple)) else image_sample

            data_df.loc[idx, 'Image'] = image_value
            images_processed_count += 1
        logger.info(f"Aligned {images_processed_count} image indices to EEG data.")
    else:
        logger.info("No image indices to process.")

    # Ensure output directory exists
    output_filepath.parent.mkdir(parents=True, exist_ok=True)
    
    # Save to CSV
    try:
        data_df.to_csv(output_filepath, float_format='%.5f', index=False) # Increased precision
        logger.info(f"Data successfully saved to {output_filepath}")
    except Exception as e:
        logger.error(f"Failed to save data to {output_filepath}: {e}", exc_info=True)


def main():
    """Main function to run the LSL recording script."""
    # options = parse_arguments()
    
    # output_filepath = Path(options.filename)
    # recording_duration_s = options.duration

    default_fname = generate_default_filename()


    output_filepath = Path(str(default_fname))
    recording_duration_s = 2000
    stop_signal_file = Path(STOP_SIGNAL_FILENAME)

    # Clean up stop signal file from previous run, if any
    if stop_signal_file.exists():
        logger.info(f"Removing existing stop signal file: {stop_signal_file}")
        try:
            stop_signal_file.unlink()
        except OSError as e:
            logger.warning(f"Could not remove stop signal file {stop_signal_file}: {e}")

    eeg_inlet = None # Initialize to ensure it's defined for finally block
    try:
        eeg_inlet, marker_inlet, image_inlet, _ = setup_lsl_inlets(
            EEG_STREAM_TYPE, MARKER_STREAM_ID, IMAGES_STREAM_ID, LSL_RESOLVE_TIMEOUT_S, INLET_MAX_CHUNKLEN_EEG
        )
        
        srate, n_channels, stream_ch_names = get_stream_info(eeg_inlet)
        if n_channels == 0:
            logger.error("EEG stream has 0 channels. Cannot proceed.")
            return

        raw_eeg_data, raw_eeg_timestamps, raw_markers, raw_images_indices = record_data(
            recording_duration_s, eeg_inlet, marker_inlet, image_inlet, stop_signal_file, PULL_CHUNK_MAX_SAMPLES_EEG
        )

        process_and_save_data(
            raw_eeg_data, raw_eeg_timestamps, raw_markers, raw_images_indices,
            stream_ch_names, output_filepath
        )

    except RuntimeError as e:
        logger.error(f"A runtime error occurred: {e}")
    except Exception as e:
        logger.error(f"An unexpected error occurred: {e}", exc_info=True)
    finally:
        # Close inlets if they were opened (pylsl might do this on garbage collection, but explicit is good)
        if eeg_inlet:
            try:
                eeg_inlet.close_stream()
                logger.info("EEG inlet closed.")
            except Exception as e_close:
                logger.warning(f"Error closing EEG inlet: {e_close}")
        # marker_inlet is handled similarly if it's not None (omitted for brevity, but good practice)

        # Clean up stop signal file if it was created and caused the stop
        if stop_signal_file.exists():
            logger.info(f"Removing stop signal file: {stop_signal_file} post-recording.")
            try:
                stop_signal_file.unlink()
            except OSError as e:
                logger.warning(f"Could not remove stop signal file {stop_signal_file} post-recording: {e}")
        
        logger.info("Script finished.")


# if __name__ == "__main__":
#     main()
