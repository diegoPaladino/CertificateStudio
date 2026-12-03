"""Local measurements: compressed bytes, pixels, layout size and OS working set."""
from pathlib import Path
import os
import sys
from PIL import Image


def image_metrics(path, layout_mm=None):
    with Image.open(path) as image:
        width,height = image.size
    return dict(pixels=[width,height],bytes=Path(path).stat().st_size,
        rgba_bytes=width*height*4,layout_mm=list(layout_mm) if layout_mm else None,
        effective_dpi=min(width/layout_mm[0],height/layout_mm[1])*25.4 if layout_mm else None)


def memory_snapshot():
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[
                (key,ctypes.c_size_t) for key in ('PeakWorkingSetSize','WorkingSetSize',
                 'QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage',
                 'QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        handle = ctypes.windll.kernel32.GetCurrentProcess
        handle.restype = wintypes.HANDLE
        measure = ctypes.windll.psapi.GetProcessMemoryInfo
        measure.argtypes = [wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        measure.restype = wintypes.BOOL
        if not measure(handle(),ctypes.byref(counters),counters.cb):
            raise OSError('Working-set measurement failed')
        return dict(working_set_bytes=counters.WorkingSetSize,peak_working_set_bytes=counters.PeakWorkingSetSize)
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024)
    return dict(working_set_bytes=None,peak_working_set_bytes=peak)
