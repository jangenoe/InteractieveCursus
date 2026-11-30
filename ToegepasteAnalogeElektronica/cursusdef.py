import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from  matplotlib import patches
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
from schemdraw import flow
import skrf as rf
from ipywidgets import interact,FloatSlider
from IPython import display
import os
if os.path.exists('/opt/homebrew/lib/libngspice.dylib'):
    # Homebrew symlink, independent of the installed libngspice version
    os.environ['NGSPICE_LIBRARY_PATH'] = '/opt/homebrew/lib/libngspice.dylib'

# PySpice >= 1.6 no longer exports the unit shortcuts (u_ns, u_ps, ...) via 'import *'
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

def spicelisting(filename,firstline=0,lastline=10000):
    ff=""
    with open(filename) as f:
        for i,line in enumerate(f):
            if i>=firstline and i<lastline:
                ff+=line.strip()+"\r"
    return display.Code(data=ff, language='spice')

if 'USEWIDGETS' in os.environ:
    usewidgets= (os.getenv('USEWIDGETS')=='True')
else:
    usewidgets=False;
    
human_format = lambda num: [f'{num/10**(3*(i-8)):.2f}{k}' for i, k in enumerate('yzafpnµm kMGTPEZY')  if num >= 10**(3*(i-8)) * 0.9995][-1]

def Sallen_and_Key_LP_draw(labels=True, Freq=1e6,angle=60,Cref=16e-12,Rout=1e5,inches_per_unit=0.5, Resistorlength=2,
                           voutlabel='Vout',vinlabel='Vin'):
    if labels:
        Rlabel='R'
        Clabel='C'
        R1label='R1'
        R2label='R2'
    else:
        k=2-2*np.cos(angle/180*np.pi)
        Rlabel=human_format(1/Cref/2/np.pi/Freq)+r'Ω'
        Clabel=human_format(Cref)+'F'
        R1label=human_format(Rout/(1+k))+r'Ω'
        R2label=human_format(k*Rout/(1+k))+r'Ω'
    with schemdraw.Drawing(inches_per_unit=inches_per_unit) as d:
     d += (op := Opamp(flip=True))
     d += ( Line( d='left', l=1.75, xy=op.in2))
     d += (R2 := Resistor( d='left',l=Resistorlength, label=Rlabel))
     d += (R1 := Resistor( d='left',l=Resistorlength, label=Rlabel))
     d += ( Dot(open=True, label=vinlabel))
     d += ( Dot( xy=R2.start))
     d += ( Capacitor( d='down', l=Resistorlength, label=Clabel))
     d += ( Ground())
     d += ( Dot( xy=R2.end))
     d += ( Line( d='up', l=1.5))
     d += ( Capacitor( d='right', tox=op.out+1, label=Clabel))
     d += ( Line( d='down', toy=op.out))
     d += ( Dot())
     d += ( Line( d='left', l=0.5, xy=op.in1))
     d += ( Line( d='down', l=1.25))
     d += (vm := Dot())
     d += ( Resistor( d='down', l=Resistorlength, label=R1label))
     d += ( Ground())
     d += ( Resistor( xy=vm.start, d='right', label=R2label, tox=op.out+0.5))
     d += ( Line( d='up', toy=op.out))
     d += ( Dot())
     d += ( Line( d='right', xy=op.out, l=2))
     d += ( Dot(open=True, label=voutlabel))
    return
    
def first_Order_LP_draw(labels=True, Freq=1e6,Cref=16e-12,inches_per_unit=0.5, Resistorlength=2, LFgain=1,
                           voutlabel='Vout',vinlabel='Vin'):
    if labels:
        Clabel='C2'
        R1label='R1'
        R2label='R2'
    else:
        R2=1/Cref/2/np.pi/Freq
        R2label=human_format(R2)+r'Ω'
        Clabel=human_format(Cref)+'F'
        R1label=human_format(R2/LFgain)+r'Ω'
    with schemdraw.Drawing(inches_per_unit=inches_per_unit) as d:
     d += (op := Opamp())
     d += ( Line( d='left', xy=op.in2, l=d.unit/4))
     d += ( Line( d='down', l=d.unit/5))
     d += ( Ground())
     d += ( Line( d='left', xy=op.in1, l=d.unit/6))
     d += (nn1 := Dot())
     d += (Rin := Resistor( d='left',  botlabel=R1label))
     d += ( Line( d='left', l=d.unit/6))
     d += ( Dot(open=True,lftlabel=vinlabel))
     d += ( Line( d='up',xy=nn1.start, l=d.unit/2))
     d += ( Dot())
     d += (Rf := Resistor(  d='right', l=d.unit*1, label=R2label))
     d += ( Dot())
     d += ( Line( d='up',xy=Rf.start, l=d.unit/2))
     d += (Cout:= Capacitor(  d='right', l=d.unit*1, label=Clabel))
     d += ( Line( d='down', toy=op.out))
     d += ( Dot())
     d += ( Line( d='left', tox=op.out))
     d += ( Line( d='right', l=d.unit/4))
     d += ( Dot(open=True,rgtlabel=voutlabel))
    return
    
    
def SCweerstand(xy,clabel='C',linit=1,neg=False):
    ''' Switched Capacitor weerstand '''
    Line(d='right',l=linit,xy=xy)
    t1=NFet(d='up')
    indot=Dot()
    t2=NFet(d='right',reverse=True)
    Ground()
    Dot(open=True,xy=t1.gate,color='green',label=r'$\phi_1$')
    Dot(open=True,xy=t2.gate,color='red',lftlabel=r'$\phi_2$')
    Capacitor(  d='right', xy=indot.start,l=3, label=clabel)
    outdot=Dot()
    t3=NFet(d='right',reverse=True)
    Ground()
    t4=NFet(d='up', xy=outdot.start)
    if neg:
        Dot(open=True,xy=t4.gate,color='red').label(r'$\phi_2$',color='red')
        Dot(open=True,xy=t3.gate,color='green').label(r'$\phi_1$',color='green',loc='left')
    else:
        Dot(open=True,xy=t4.gate,color='green').label(r'$\phi_1$')
        Dot(open=True,xy=t3.gate,color='red').label(r'$\phi_2$',loc='left')
    Line(d='right',l=1,xy=t4.source)
    
def freqs_resp(ba_array,Dmin=1,Dmax=5,lowDB=-100, Npts = 1024,fsize=(6,4),legend=[],Printcoef=True,ShowGraf=True):
    """
        b = ndarray of numerator coefficients
        a = ndarray of denominator coefficents
     Dmin = start frequency as 10**Dmin
     Dmax = stop frequency as 10**Dmax
    lowDB = lowest transfer function amplitude (in DB)
     Npts = number of points to plot; defult is 1024
    fsize = figure size; defult is (6,4) inches
    """
    f = np.logspace(Dmin,Dmax,Npts)
    if ShowGraf:
        fig, ax = plt.subplots(2,1 ,sharex=True,figsize=fsize)
    index=0
    for ba in ba_array:
        if Printcoef:
            ib=len(ba[0])-1
            print("Veelterm coefficienten teller: M=",ib)
            for bb in ba[0]:
                print ("b[",ib,"] =",bb)
                ib-=1
            ia=len(ba[1])-1
            print("Veelterm coefficienten noemer: N=", ia)
            for aa in ba[1]:
                print ("a[",ia,"] =",aa)
                ia-=1
        if ShowGraf:
            w,H = signal.freqs(ba[0],ba[1],2*np.pi*f)
            if legend==[]:
                ax[0].semilogx(f,20*np.log10(np.abs(H)))
            else:
                ax[0].semilogx(f,20*np.log10(np.abs(H)),label=legend[index])
                index+=1
            ax[1].semilogx(f,np.angle(H)/np.pi*180)
    if ShowGraf:
        ax[0].set_ylabel(r'Gain (dB)')
        ax[0].set_title(r'Frequency Response - Magnitude')
        ax[0].grid()
        ax[0].set_xlim([10**Dmin,10**Dmax]);
        ax[0].set_ylim([lowDB,5]);
        if not(legend==[]):
            ax[0].legend()
        ax[1].set_xlabel(r'Frequency (Hz)')
        ax[1].set_ylabel(r'Phase (graden)')
        ax[1].set_title(r'Frequency Response - Phase')
        ax[1].set_xlim([10**Dmin,10**Dmax]);
        ax[1].set_yticks([-180,-90,0,90,180])
        ax[1].grid();
        plt.show();
        
def polen_nullen(z,p,circelarray,fsize=(6,6),Printcoef=True,ShowGraf=True):
    if Printcoef:
        ib=1
        print("Lijst der nullen: M=", len(z))
        for bb in z:
            print ("z[",ib,"] =",bb)
            ib+=1
        ia=1
        print("Lijst der polen: N=", len(p))
        for aa in p:
            print ("p[",ia,"] =",aa)
            ia+=1
    if ShowGraf:
        fig, ax = plt.subplots(1,1, figsize=fsize)
        for circel in circelarray:
            ax.add_patch(patches.Ellipse((0,2*np.pi*circel[2]), width=4*np.pi*circel[0], height=4*np.pi*circel[1], fill=False, color='black', ls='dashed'))
        t1 = plt.plot(z.real, z.imag, 'go', ms=10)
        plt.setp( t1, markersize=5.0, markeredgewidth=1.5, markeredgecolor='k', markerfacecolor='g')
        t2 = plt.plot(p.real, p.imag, 'rx', ms=10)
        plt.setp( t2, markersize=5.0, markeredgewidth=1.5, markeredgecolor='r', markerfacecolor='r')
        ax.spines['left'].set_position('center')
        ax.spines['bottom'].set_position('center')
        ax.spines['right'].set_visible(False)
        ax.spines['top'].set_visible(False)
        plt.show();