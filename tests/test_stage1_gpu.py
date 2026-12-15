"""Stage 1 models use the GPU when there is one and fall back to the CPU when it fails.
Every model library is faked, so these tests run offline and need no GPU."""
import sys
import types
import unittest
from unittest import mock

import librosa  # noqa: F401  imported once here; patch.dict(sys.modules) must not re-import it
import numpy as np
import torch  # noqa: F401

librosa.load  # librosa loads lazily; load it now, outside the patched blocks


class FakeWhisper:
    made = []          # (device, compute_type) of every model built
    fail_on = set()    # devices whose transcription raises

    def __init__(self, size, device, compute_type):
        self.device = device
        FakeWhisper.made.append((device, compute_type))

    def transcribe(self, path, **kw):
        if self.device in FakeWhisper.fail_on:
            def broken():
                raise RuntimeError('Library cublas64_12.dll is not found')
                yield
            return broken(), None
        word = types.SimpleNamespace(word=' hi', start=0.0, end=0.5, probability=0.9)
        seg = types.SimpleNamespace(start=0.0, end=0.5, text=' hi', avg_logprob=-0.1, words=[word])
        return iter([seg]), types.SimpleNamespace(language='en')


class TranscribeLocalTest(unittest.TestCase):
    def run_it(self, gpus, fail_on=()):
        FakeWhisper.made, FakeWhisper.fail_on = [], set(fail_on)
        fakes = {'faster_whisper': types.SimpleNamespace(WhisperModel=FakeWhisper),
                 'ctranslate2': types.SimpleNamespace(get_cuda_device_count=lambda: gpus)}
        from app.stage1 import transcribe
        with mock.patch.dict(sys.modules, fakes):
            result, edges = transcribe.transcribe_local('a.mp3')
        self.assertEqual(result['segments'][0]['text'], 'hi')
        return FakeWhisper.made

    def test_gpu_float16_when_available(self):
        self.assertEqual(self.run_it(gpus=1), [('cuda', 'float16')])

    def test_cpu_when_no_gpu(self):
        self.assertEqual(self.run_it(gpus=0), [('cpu', 'int8')])

    def test_cpu_fallback_when_gpu_fails(self):
        self.assertEqual(self.run_it(gpus=1, fail_on={'cuda'}), [('cuda', 'float16'), ('cpu', 'int8')])


class FakePipeline:
    def __init__(self, fail_on_cuda):
        self.device, self.fail_on_cuda, self.moves = 'cpu', fail_on_cuda, []

    def to(self, device):
        self.device = str(device)
        self.moves.append(self.device)
        return self

    def __call__(self, data, **kw):
        if self.device == 'cuda' and self.fail_on_cuda:
            raise RuntimeError('CUDA out of memory')
        turn = types.SimpleNamespace(start=0.0, end=1.0)
        return types.SimpleNamespace(speaker_diarization=[(turn, 'A')])


class DiarizeTest(unittest.TestCase):
    def run_it(self, gpu, fail_on_cuda=False):
        pipe = FakePipeline(fail_on_cuda)
        audio_mod = types.SimpleNamespace(Pipeline=types.SimpleNamespace(from_pretrained=lambda *a, **k: pipe))
        from app.stage1 import speakers
        with mock.patch.dict(sys.modules, {'pyannote': types.ModuleType('pyannote'), 'pyannote.audio': audio_mod}), \
                mock.patch('librosa.load', return_value=(np.zeros(16000, dtype=np.float32), 16000)), \
                mock.patch('app.stage1.gpu.cuda_ok', return_value=gpu):
            turns = speakers.diarize('a.mp3', hf_token='x')
        self.assertEqual(turns[0]['speaker_id'], 'SPK1')
        return pipe.moves

    def test_moves_pipeline_to_gpu(self):
        self.assertEqual(self.run_it(gpu=True), ['cuda'])

    def test_stays_on_cpu_without_gpu(self):
        self.assertEqual(self.run_it(gpu=False), [])

    def test_cpu_fallback_when_gpu_fails(self):
        self.assertEqual(self.run_it(gpu=True, fail_on_cuda=True), ['cuda', 'cpu'])


class DetectTest(unittest.TestCase):
    def run_it(self, gpu, fail_on_cuda=False):
        made = []

        class FakeSED:
            def __init__(self, checkpoint_path=None, device='cuda'):
                self.device = device
                made.append(device)

            def inference(self, batch):
                if self.device == 'cuda' and fail_on_cuda:
                    raise RuntimeError('CUDA out of memory')
                frames = np.zeros((1, 100, 527))
                frames[0, 10:60, 16] = 0.9     # Laughter is class 16 in the fake label list
                return frames

        labels = ['x'] * 527
        labels[16], labels[137] = 'Laughter', 'Music'
        panns = types.SimpleNamespace(SoundEventDetection=FakeSED, labels=labels)
        from app.stage1 import sound_events
        with mock.patch.dict(sys.modules, {'panns_inference': panns}), \
                mock.patch.object(sound_events, 'ensure_panns_files'), \
                mock.patch('librosa.load', return_value=(np.zeros(sound_events.SR * 2, dtype=np.float32), 32000)), \
                mock.patch('app.stage1.gpu.cuda_ok', return_value=gpu):
            events = sound_events.detect('a.mp3')
        self.assertEqual([e['type'] for e in events], ['laughter'])
        return made

    def test_gpu_when_available(self):
        self.assertEqual(self.run_it(gpu=True), ['cuda'])

    def test_cpu_without_gpu(self):
        self.assertEqual(self.run_it(gpu=False), ['cpu'])

    def test_cpu_fallback_when_gpu_fails(self):
        self.assertEqual(self.run_it(gpu=True, fail_on_cuda=True), ['cuda', 'cpu'])


if __name__ == '__main__':
    unittest.main()
