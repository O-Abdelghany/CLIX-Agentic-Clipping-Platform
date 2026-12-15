"""GPU helpers for the Stage 1 models (faster-whisper, pyannote, PANNs).

The laptop GPU has 8 GB, so the models run one after another and each one
frees its GPU memory before the next is loaded. When there is no usable GPU,
each model runs on the CPU instead (slower, same results).
"""
import gc
import os
import sys
from pathlib import Path


def cuda_ok():
    """True when torch sees a CUDA GPU."""
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:
        return False


def free_gpu():
    """Give the GPU memory of deleted models back, so the next model fits."""
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def add_cuda_dlls():
    """Windows only: faster-whisper needs the CUDA 12 cuBLAS and cuDNN 9 DLLs.
    pip installs them under site-packages/nvidia/*/bin; tell Windows to look there."""
    if sys.platform != 'win32':
        return
    try:
        import nvidia
    except ImportError:
        return
    for base in nvidia.__path__:
        for lib in ('cublas', 'cudnn', 'cuda_nvrtc'):
            folder = Path(base) / lib / 'bin'
            if folder.is_dir() and str(folder) not in os.environ.get('PATH', ''):
                os.add_dll_directory(str(folder))
                os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
