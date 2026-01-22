import matplotlib

matplotlib.use('TkAgg')
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns
from scipy.signal import butter, lfilter, lfilter_zi
from time import sleep
from pylsl import StreamInlet, resolve_byprop
from optparse import OptionParser
from threading import Thread

# Set visual style
sns.set_theme(style="whitegrid")


def parse_arguments():
    """Parse command line arguments"""
    parser = OptionParser()

    parser.add_option("-w", "--window",
                      dest="window", type='float', default=5.,
                      help="window length to display in seconds.")
    parser.add_option("-s", "--scale",
                      dest="scale", type='float', default=100,
                      help="scale in uV")
    parser.add_option("-r", "--refresh",
                      dest="refresh", type='float', default=0.2,
                      help="refresh rate in seconds.")
    parser.add_option("-f", "--figure",
                      dest="figure", type='string', default="15x6",
                      help="window size.")

    return parser.parse_args()


def find_eeg_stream():
    """Find and return EEG stream"""
    print("looking for an ExG stream...")
    streams = resolve_byprop('type', 'ExG', timeout=2)

    if len(streams) == 0:
        raise RuntimeError("Can't find ExG stream")

    print("Start acquiring data")
    return streams


def on_click(event):
    """Handle mouse click events"""
    print((event.button, event.x, event.y, event.xdata, event.ydata))


class LSLViewer:
    def __init__(self, stream, fig, axes, window, scale, dejitter=True):
        """Initialize the LSL Viewer"""
        self.stream = stream
        self.window = window
        self.scale = scale
        self.dejitter = dejitter
        self.inlet = StreamInlet(stream, max_chunklen=buf)
        self.filter = True
        self.started = False

        # Get stream info
        info = self.inlet.info()
        description = info.desc()

        self.sfreq = info.nominal_srate()
        self.n_samples = int(self.sfreq * self.window)
        self.n_chan = info.channel_count()

        # Get channel names
        self.ch_names = self._get_channel_names(description)

        # Connect event handlers
        fig.canvas.mpl_connect('key_press_event', self.on_key_press)
        fig.canvas.mpl_connect('button_press_event', on_click)

        self.fig = fig
        self.axes = axes
        self.axes_right = None

        sns.despine(left=True)

        # Initialize data arrays
        self.data = np.zeros((self.n_samples, self.n_chan))
        self.times = np.arange(-self.window, 0, 1. / self.sfreq)

        # Setup plot lines
        self.lines = self._setup_plot_lines()

        # Configure axes
        self._setup_axes()

        self.display_every = int(0.2 / (12 / self.sfreq))

        # Setup filter
        self.bf, self.af = butter(4, np.array([1, 40]) / (self.sfreq / 2.), 'bandpass')
        zi = lfilter_zi(self.bf, self.af)
        self.filt_state = np.tile(zi, (self.n_chan, 1)).transpose()
        self.data_f = np.zeros((self.n_samples, self.n_chan))

    def _get_channel_names(self, description):
        """Extract channel names from stream description"""
        ch_names = []
        ch = description.child('channels').first_child()
        ch_names.append(ch.child_value('label'))

        for i in range(self.n_chan - 1):
            ch = ch.next_sibling()
            ch_names.append(ch.child_value('label'))

        return ch_names

    def _setup_plot_lines(self):
        """Create and return plot lines"""
        lines = []
        for ii in range(self.n_chan):
            line, = self.axes.plot(self.times[::subsample],
                                   self.data[::subsample, ii] - ii, lw=1)
            lines.append(line)
        return lines

    def _setup_axes(self):
        """Configure plot axes"""
        impedances = np.std(self.data, axis=0)

        self.axes.set_ylim(-self.n_chan + 0.5, 0.5)
        ticks = np.arange(0, -self.n_chan, -1)

        self.axes.set_xlabel('Time (s)')
        self.axes.xaxis.grid(False)
        self.axes.set_yticks(ticks)

        # Left side labels with channel name and amplitude value
        left_labels = ['%s a %.1f' % (self.ch_names[ii], self.data[0, ii])
                       for ii in range(self.n_chan)]
        self.axes.set_yticklabels(left_labels)

        # Create right side y-axis for impedance values
        self.axes_right = self.axes.twinx()
        self.axes_right.set_ylim(-self.n_chan + 0.5, 0.5)
        self.axes_right.set_yticks(ticks)

        # Right side labels with impedance values
        right_labels = ['i - %.1f' % impedances[ii] for ii in range(self.n_chan)]
        self.axes_right.set_yticklabels(right_labels)

    def update_plot(self):
        """Update the plot with new data"""
        k = 0
        while self.started:
            samples, timestamps = self.inlet.pull_chunk(timeout=1.0, max_samples=12)
            if timestamps:
                if self.dejitter:
                    timestamps = np.float64(np.arange(len(timestamps)))
                    timestamps /= self.sfreq
                    timestamps += self.times[-1] + 1. / self.sfreq

                # Update times and data
                self.times = np.concatenate([self.times, timestamps])
                self.n_samples = int(self.sfreq * self.window)
                self.times = self.times[-self.n_samples:]
                self.data = np.vstack([self.data, samples])
                self.data = self.data[-self.n_samples:]

                # Apply filter
                filt_samples, self.filt_state = lfilter(
                    self.bf, self.af,
                    samples,
                    axis=0, zi=self.filt_state)
                self.data_f = np.vstack([self.data_f, filt_samples])
                self.data_f = self.data_f[-self.n_samples:]

                k += 1
                if k == self.display_every:
                    # Update plot
                    self._redraw_plot()
                    k = 0
            else:
                sleep(0.2)

    def _redraw_plot(self):
        """Redraw the plot with current data"""
        if self.filter:
            plot_data = self.data_f
        else:
            plot_data = self.data - self.data.mean(axis=0)

        for ii in range(self.n_chan):
            self.lines[ii].set_xdata(self.times[::subsample] - self.times[-1])
            self.lines[ii].set_ydata(plot_data[::subsample, ii] / self.scale - ii)

        impedances = np.std(plot_data, axis=0)

        # Update left side labels (channel name and amplitude)
        left_labels = ['%s  %.1f' % (self.ch_names[ii], self.data[0, ii])
                       for ii in range(self.n_chan)]
        self.axes.set_yticklabels(left_labels)

        # Update right side labels (impedance values)
        right_labels = ['imp: %.1f' % impedances[ii] for ii in range(self.n_chan)]
        self.axes_right.set_yticklabels(right_labels)

        self.axes.set_xlim(-self.window, 0)
        self.fig.canvas.draw()

    def on_key_press(self, event):
        """Handle keyboard events"""
        if event.key == '/':
            self.scale *= 1.2
        elif event.key == '*':
            self.scale /= 1.2
        elif event.key == '+':
            self.window += 1
        elif event.key == '-':
            if self.window > 1:
                self.window -= 1
        elif event.key == 'd':
            self.filter = not self.filter

    def start(self):
        """Start the viewer thread"""
        self.started = True
        self.thread = Thread(target=self.update_plot)
        self.thread.daemon = True
        self.thread.start()

    def stop(self):
        """Stop the viewer thread"""
        self.started = False


def display_help():
    """Display help information"""
    help_str = """
            toggle filter : d
            toogle full screen : f
            zoom out : /
            zoom in : *
            increase time scale : -
            decrease time scale : +
           """
    print(help_str)


def main():
    """Main function"""
    # Global constants
    global subsample, buf
    subsample = 2
    buf = 12

    # Parse arguments
    options, _ = parse_arguments()

    window = options.window
    scale = options.scale
    figsize = np.int16(options.figure.split('x'))

    # Find EEG stream
    streams = find_eeg_stream()

    # Setup figure and viewer
    fig, axes = plt.subplots(1, 1, figsize=figsize, sharex=True)
    lslv = LSLViewer(streams[0], fig, axes, window, scale)

    # Display help and start the viewer
    display_help()
    lslv.start()

    # Show plot
    plt.ioff()
    plt.show()

    # Stop viewer when plot is closed
    lslv.stop()


if __name__ == "__main__":
    main()