"""diarize_cloud with a fake pyannoteAI server: no key, no internet, no cost."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.stage1 import speakers


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class CloudSpeakerTests(unittest.TestCase):
    def test_upload_job_and_turns(self):
        sent = []

        def post(url, json=None, headers=None, timeout=None):
            sent.append((url, json))
            return FakeResponse({'url': 'https://upload.example/put'} if url.endswith('/media/input')
                                else {'jobId': 'job1', 'status': 'created'})

        def get(url, headers=None, timeout=None):
            return FakeResponse({'status': 'succeeded', 'output': {'diarization': [
                {'speaker': 'SPEAKER_01', 'start': 2.0, 'end': 3.0},
                {'speaker': 'SPEAKER_00', 'start': 0.5, 'end': 1.5}]}})

        fake = mock.Mock(post=post, get=get, put=lambda *a, **k: FakeResponse({}))
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / 'ep' / 'stage0' / 'audio.mp3'
            audio.parent.mkdir(parents=True)
            audio.write_bytes(b'fake')
            cache = Path(tmp) / 'speakers_cloud_2.json'
            with mock.patch.dict('sys.modules', {'requests': fake}), mock.patch.object(speakers.time, 'sleep'):
                turns = speakers.diarize_cloud(audio, api_key='k', num_speakers=2, cache=cache)
            self.assertEqual([(t['speaker_id'], t['start']) for t in turns], [('SPK1', 0.5), ('SPK2', 2.0)])
            self.assertEqual(sent[1][1]['numSpeakers'], 2)          # the speaker count reaches the cloud
            self.assertEqual(json.loads(cache.read_text()), turns)   # saved, so a re-run costs nothing


if __name__ == '__main__':
    unittest.main()
