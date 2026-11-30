import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from matplotlib import patches
import scipy.signal as signal
import numpy as np
import re
from pathlib import Path
from PySpice.Probe.Plot import plot
from PySpice.Spice.Netlist import Circuit
from PySpice.Unit import *
import PySpice.Unit
import schemdraw
from schemdraw.elements import *
import skrf as rf
from ipywidgets import interact,FloatSlider
from IPython import display
from pygments import lexers, highlight
from pygments.formatters import HtmlFormatter
from myspicelexer import SpiceLexer
import os
if os.path.exists('/opt/homebrew/lib/libngspice.dylib'):
    # Homebrew symlink, independent of the installed libngspice version
    os.environ['NGSPICE_LIBRARY_PATH'] = '/opt/homebrew/lib/libngspice.dylib'

# PySpice >= 1.6 no longer exports the unit shortcuts (u_V, u_mA, ...) via 'import *'
globals().update({name: getattr(PySpice.Unit, name) for name in dir(PySpice.Unit) if name.startswith('u_')})

try:
    from PySpice.Spice.Parser import SpiceParser
except ImportError:
    # PySpice >= 1.6: the SpiceParser class is gone and its successor
    # (SpiceFile + Builder) cannot yet translate these netlists.
    from PySpice.Spice.Simulator import Simulator
    from PySpice.Probe.WaveForm import WaveForm
    from PySpice.Unit.Unit import UnitValue

    from PySpice.Spice.Parser import ElementData

    # The element table of the new parser is filled before the element classes
    # exist (circular import), which breaks e.g. SpiceLibrary; rebuild it now.
    if not ElementData.elements:
        ElementData._init()

    class SpiceParser:
        """Drop-in replacement for the PySpice 1.5 ``SpiceParser``.

        Instead of parsing the netlist in Python, the netlist text is passed
        unchanged to ngspice as raw SPICE code. Elements can still be added to
        the circuit afterwards, but the elements of the netlist file are not
        accessible as Python objects.

        Parameters
        ----------
        path : str or pathlib.Path
            Path of the SPICE netlist file (``.sp`` / ``.cir``), relative to the
            current working directory or absolute.

        Notes
        -----
        As in any SPICE deck, the first line of the file is the title line,
        also when it does not start with ``*``; it becomes the circuit title.
        """

        def __init__(self, path):
            self._path = Path(path)

        def build_circuit(self):
            """Return a circuit containing the netlist as raw SPICE code.

            Returns
            -------
            PySpice.Spice.Netlist.Circuit
                Circuit titled after the first line of the file, with the
                remaining lines in ``circuit.raw_spice``.
            """
            title, _, body = self._path.read_text().partition('\n')
            title = re.sub(r'^\s*(\*|\.title\b)\s*', '', title, flags=re.IGNORECASE).strip()
            circuit = Circuit(title or self._path.stem)
            circuit.raw_spice = body
            return circuit

    _simulator = None

    def _circuit_simulator(self, **kwargs):
        """Recreate the removed ``Circuit.simulator()`` method of PySpice 1.5.

        Parameters
        ----------
        **kwargs
            Simulation options passed on to ``Simulator.simulation``, e.g.
            ``temperature`` [°C] and ``nominal_temperature`` [°C].

        Returns
        -------
        PySpice.Spice.Simulation.Simulation
            Simulation object providing ``operating_point``, ``ac``,
            ``transient``, ... analyses.
        """
        global _simulator
        if _simulator is None:
            _simulator = Simulator.factory()
        return _simulator.simulation(self, **kwargs)

    Circuit.simulator = _circuit_simulator

    def _waveform_array_ufunc_plain(self, ufunc, method, *inputs, **kwargs):
        """Apply numpy ufuncs to waveforms as plain arrays in SI units.

        The unit arithmetic of PySpice 1.6 waveforms is unreliable: it raises
        ``NotImplementedError`` for e.g. ``np.isnan`` (used by matplotlib) and
        ``np.angle``, and silently gives wrong results for e.g. ``np.divide``
        with ``out=``/``where=`` (used by ``scipy.integrate.simpson``). The
        notebooks only need numerical values, so units are dropped.

        Parameters
        ----------
        ufunc : numpy.ufunc
            The ufunc being applied.
        method : str
            Ufunc method name (``'__call__'``, ``'reduce'``, ...).
        *inputs
            Ufunc operands (waveforms, unit values, arrays or scalars).
        **kwargs
            Extra ufunc keyword arguments.

        Returns
        -------
        numpy.ndarray or scalar
            Result computed on the plain values [SI units].
        """
        def plain(x):
            if isinstance(x, np.ndarray):
                return x.view(np.ndarray)
            if isinstance(x, UnitValue):
                return float(x)
            if isinstance(x, tuple):
                return tuple(plain(y) for y in x)
            return x
        kwargs = {key: plain(value) for key, value in kwargs.items()}
        return getattr(ufunc, method)(*[plain(x) for x in inputs], **kwargs)

    WaveForm.__array_ufunc__ = _waveform_array_ufunc_plain

usewidgets=False;

def spicelistingtest(filename,firstline=0,lastline=10000,name=None,caption=None):
    """Display SPICE listing with custom lexer highlighting"""
    ff=""
    with open(filename) as f:
        for i,line in enumerate(f):
            if i>=firstline and i<lastline:
                ff+=line.strip()+"\r"
    
    lexer = SpiceLexer()
    formatter = HtmlFormatter(cssclass='highlight spice')
    highlighted = highlight(ff, lexer, formatter)
    
    # Add inline CSS for Jupyter notebook compatibility - force dark theme
    inline_css = """
    <style>
    .highlight.spice {
        background-color: #1a202c !important;
        color: #e2e8f0 !important;
        border: 1px solid #4a5568 !important;
        border-radius: 6px;
        padding: 12px;
        font-family: 'SFMono-Regular', 'Monaco', 'Inconsolata', 'Roboto Mono', monospace;
        margin: 8px 0;
        box-shadow: 0 2px 4px rgba(0, 0, 0, 0.3);
    }
    /* Force dark background and light text on ALL elements */
    .highlight.spice *,
    .highlight.spice pre,
    .highlight.spice code {
        background-color: transparent !important;
        color: #e2e8f0 !important;
    }
    /* Override JupyterLab theme variations specifically */
    html[data-theme="light"] .highlight.spice,
    html[data-jp-theme-light="true"] .highlight.spice,
    .jp-mod-light .highlight.spice {
        background-color: #1a202c !important;
        color: #e2e8f0 !important;
    }
    html[data-theme="light"] .highlight.spice *,
    html[data-jp-theme-light="true"] .highlight.spice *,
    .jp-mod-light .highlight.spice * {
        color: #e2e8f0 !important;
        background-color: transparent !important;
    }
    /* SPICE Token Colors - all with !important */
    .highlight.spice .c { color: #68d391 !important; font-style: italic; }
    .highlight.spice .k { color: #63b3ed !important; font-weight: bold; }
    .highlight.spice .o { color: #f6e05e !important; }
    .highlight.spice .n { color: #e2e8f0 !important; }
    .highlight.spice .nf { color: #81e6d9 !important; }
    .highlight.spice .m { color: #d6bcfa !important; }
    .highlight.spice .s { color: #9ae6b4 !important; }
    .highlight.spice .err { color: #f56565 !important; }
    .highlight.spice .x { color: #e2e8f0 !important; }
    .highlight.spice .nb { color: #63b3ed !important; }
    .highlight.spice .nc { color: #81e6d9 !important; font-weight: bold; }
    .highlight.spice .nn { color: #81e6d9 !important; }
    .highlight.spice .nt { color: #63b3ed !important; font-weight: bold; }
    .highlight.spice .nv { color: #e2e8f0 !important; }
    .highlight.spice .mi { color: #d6bcfa !important; }
    .highlight.spice .mf { color: #d6bcfa !important; }
    .highlight.spice .mh { color: #d6bcfa !important; }
    .highlight.spice .mo { color: #d6bcfa !important; }
    .highlight.spice .sb { color: #9ae6b4 !important; }
    .highlight.spice .sc { color: #9ae6b4 !important; }
    .highlight.spice .sd { color: #9ae6b4 !important; font-style: italic; }
    .highlight.spice .s2 { color: #9ae6b4 !important; }
    .highlight.spice .se { color: #d6bcfa !important; font-weight: bold; }
    .highlight.spice .sh { color: #9ae6b4 !important; }
    .highlight.spice .si { color: #9ae6b4 !important; }
    .highlight.spice .sr { color: #9ae6b4 !important; }
    .highlight.spice .s1 { color: #9ae6b4 !important; }
    </style>
    """
    
    return display.HTML(inline_css + highlighted)

def spicelisting(filename,firstline=0,lastline=10000):
    ff=""
    with open(filename) as f:
        for i,line in enumerate(f):
            if i>=firstline and i<lastline:
                ff+=line.strip()+"\r"
    return display.Code(data=ff, language='spice')

def plotZ(Z, frequencies):
    """Plot complex impedance on a logarithmic frequency scale"""
    magnitude = np.abs(Z)
    phase = np.angle(Z) * 180/np.pi  # Convert to degrees
    
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 8))
    
    # Magnitude plot
    ax1.semilogx(frequencies, magnitude)
    ax1.set_ylabel(r'|Z| (Ω)')
    ax1.grid(True, which="both", ls="-", alpha=0.3)
    ax1.set_title(r'Impedance Magnitude')
    
    # Phase plot
    ax2.semilogx(frequencies, phase)
    ax2.set_xlabel(r'Frequency (Hz)')
    ax2.set_ylabel(r'∠Z (degrees)')
    ax2.grid(True, which="both", ls="-", alpha=0.3)
    ax2.set_title(r'Impedance Phase')
  


