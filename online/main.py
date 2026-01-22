import sys
import queue
import threading
from tkinter import Tk
from tkinter.ttk import Style

# UPDATED: Import only the class, not 'root'
from p300_gui_online_no_target import P300GridWindow


target = False  # Online mode - no predetermined target

from lsl_record_online import eeg_record

workQueue = queue.Queue(1)

def experiment(workQueue):
    # UPDATED: Initialize Tk root here
    root = Tk()
    
    root.configure(background='black')
    root.style = Style()
    root.style.configure('TButton', background='black')
    root.style.configure('TButton', foreground='grey')
    
    # UPDATED: Initialize the P300 Grid Window
    main_window = P300GridWindow(root, workQueue)
    
    root.mainloop()

# Start classifier thread
t = threading.Thread(target=eeg_record, args=(workQueue, target))
t.daemon = True  # Thread will close when main program exits
t.start()

# Start GUI
experiment(workQueue)