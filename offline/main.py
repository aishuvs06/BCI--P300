import sys
import queue
import threading
from tkinter import Tk
from tkinter.ttk import Style

# UPDATED: Import only the class, not 'root'
from p300_gui_offline import P300GridWindow

target = True

from lsl_record_offline import main

workQueue = queue.Queue(1)

def experiment(workQueue):
    # UPDATED: Initialize Tk root here
    root = Tk()
    
    root.configure(background='black')
    root.style = Style()
    root.style.configure('TButton', background='black')
    root.style.configure('TButton', foreground='grey')
    
    # UPDATED: Initialize the new Grid Window
    main_window = P300GridWindow(root, workQueue)
    
    root.mainloop()

# t = threading.Thread(target=main, args=(workQueue, target))
t = threading.Thread(target=main)

t.start()

experiment(workQueue)

# t.start()