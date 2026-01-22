from pathlib import Path
import pickle
import threading
from time import strftime, time, sleep, gmtime

import numpy as np
import pandas as pd
from mne.decoding import Vectorizer
from pylsl import StreamInlet, resolve_byprop
from pyriemann.estimation import XdawnCovariances
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis as LDA
from sklearn.pipeline import make_pipeline

import sys
import os
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from utils.helper import df_to_raw, getEpochs


# Default values
# DEFAULT_DATA_DIR = Path("online/data")
PROJECT_ROOT = Path(__file__).resolve().parent.parent

MODELS_DIR = PROJECT_ROOT / "resources" / "models"

DEFAULT_DATA_DIR = PROJECT_ROOT / "resources" / "data" / "online"
DEFAULT_FILENAME_TEMPLATE = "P300_ONLINE_{timestamp}.csv"

global_df = pd.DataFrame()
_global_lock = threading.Lock()
# record whether we've already saved the recorded data to avoid double-saves
_global_saved = False
_global_saved_path = None

def generate_default_filename() -> Path:
    """Generates a default filename for the recording."""
    timestamp_str = strftime("%Y-%m-%d-%H.%M.%S", gmtime())
    filename = DEFAULT_FILENAME_TEMPLATE.format(timestamp=timestamp_str)
    return DEFAULT_DATA_DIR / filename


################# INITIALIZE EEG RECORDING ##################  
def eeg_record(workQueue , target = True):
    global global_df

    main_thread = threading.main_thread()
    
    # model path
    pkl_filename = '/Users/ghanathvootukuru/dev/P300_SHA-2/utils/data/sit_Xdawn + RegLDA_cb_model.pkl'

    # dejitter timestamps
    dejitter = False

    print("looking for an ExG stream...")
    streams = resolve_byprop('type', 'ExG', timeout=2)
    if len(streams) == 0:
        raise RuntimeError("Cant find ExG stream")
    print("Start aquiring data")
    inlet = StreamInlet(streams[0], max_chunklen=12)
    eeg_time_correction = inlet.time_correction()
    
    sleep(10)
    
    print("looking for a Markers stream...")
    marker_streams = resolve_byprop('source_id', 'marker_stream', timeout=2)
    if marker_streams:
        inlet_marker = StreamInlet(marker_streams[0])
        marker_time_correction = inlet_marker.time_correction()
        print("Found Markers stream !")
    else:
        inlet_marker = False
        print("Cant find Markers stream")

    info = inlet.info()
    description = info.desc()

    freq = info.nominal_srate()
    Nchan = info.channel_count()

    ch = description.child('channels').first_child()
    ch_names = [ch.child_value('label')]
    for i in range(1, Nchan):
        ch = ch.next_sibling()
        ch_names.append(ch.child_value('label'))

    ######################### DEFINE SKLEARN MODEL ###########################
    lda = LDA(shrinkage='auto', solver='eigen') #Regularized LDA
    n_components = 3    
    model = make_pipeline(XdawnCovariances(n_components, 
                                estimator='oas'), Vectorizer(), lda)    
    # Load from file
    with open(pkl_filename, 'rb') as file:
        model = pickle.load(file)
        print('Successfully loaded the model !')
    t_init = time()
    print('Start recording at time t=%.3f' % t_init)


    ######################### GET EEG DATA & PREDICT ###########################
    count_letter = 0
    while count_letter < 250 : #arbitrary 250 letter limit (wouldn't fit anyways)
        res = []
        timestamps = []
        markers = []
        m = False

        try:
            while True:
                data, timestamp = inlet.pull_chunk(timeout=1.0,
                                                max_samples=12)
                if timestamp:
                    res.append(data)
                    timestamps.extend(timestamp)

                # marker
                if inlet_marker:
                    marker, timestamp = inlet_marker.pull_sample(timeout=0.0)
                    if marker != None:
                        print(timestamp, marker)
                        # if 88 in marker:
                        #     print("Found Start flash")
                        if 99 in marker:
                            m = True    
                        if timestamp:
                            markers.append([marker, timestamp])

                res_np = np.concatenate(res, axis=0) # shape = (len(timestamps), num_channels)
                timestamps_np = np.array(timestamps) # eeg timestamps | shape = (len(timestamps), )

                ch_names = ['Pz', 'Cz', 'P3', 'P4']
                res_for_df = np.c_[timestamps_np, res_np] # shape = (len(timestamps), num_channel+1)
                data = pd.DataFrame(data=res_for_df, columns=['timestamps'] + ch_names)
                
                data['Marker'] = 0
                # process markers:
                count_m = 0
                ix_ = []
                for marker in markers[:-1]:
                    if marker == 99:
                        break
                    # find index of markers
                    ix = np.argmin(np.abs(marker[1] - timestamps_np))
                    ix_.append(ix)
                    data.loc[ix, 'Marker'] = marker[0][0]        
                    count_m += 1

                if m == True:
                    break
                
            print("count_m ", count_m) # should get 121
            #commented out to allow for easy changing of # of flashes, refer to print statement above to verify correct count_m
            #assert count_m == 121 # 120 flash markers (from 24 flashes * 5 epochs) + 1 '99' marker

        
        
            data.loc[ix_[0], 'Marker'] = 0
            df = data.iloc[ix_[0]:ix_[-1]+1000]

            print("df", df.head())

            # if global_df.empty:
            #     global_df = df
            # else:
            #     global_df = pd.concat([global_df, df], ignore_index=True)

            global_df = pd.concat([global_df, df], ignore_index=True)

            df = df.drop(["timestamps"], axis=1)

            # print("="*20)
            # print(df['Marker'].value_counts()) # 1:110, 2:10
            # print("="*20)

            raw = df_to_raw(df)

            print("raw:", raw.info['ch_names'])

            raw.notch_filter(np.arange(60, 125, 60), filter_length='auto', phase='zero') #250/2 based on Nyquist Theorem
            raw.filter(1, 20, method='iir')

            if target :
                event_id = {'Non-Target': 1, 'Target' : 2}
            else :
                event_id = {'Non-Target': 1}
                
            tmin, tmax = 0.2, 0.5
            picks = 'eeg'
            epochs, drop_idx = getEpochs(raw, event_id, tmin, tmax, picks)

            X = epochs.get_data()
            ix_ = ix_[1:]
            final_idx = [] # eeg index
            final_idx_x = [] # for x
            for i in range(len(ix_)):
                if i not in drop_idx:
                    final_idx.append(ix_[i])
                    final_idx_x.append(i)
                    
            pred = model.predict(X)
            final_idx_x = np.array(final_idx_x)

            print(final_idx_x.shape, final_idx_x) # (120,) (120,)
            pred_out = final_idx_x[np.argwhere(pred==2)]
            # print(pred_out)  
            
            workQueue.put(pred_out)
            print("******** Put pred_out to Q successfully *********")
            # print("eeg_record QUEUE", workQueue)
            
            count_letter += 1

        finally:
            print("Recording stopped by user")
            filename = generate_default_filename()
            filename.parent.mkdir(parents=True, exist_ok=True)
            print(f"Saving recorded data to {filename}...")
            global_df.to_csv(filename, index=False)
