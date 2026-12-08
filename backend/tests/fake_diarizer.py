class FakeDiarizer:
    def __init__(self, turns=(), error=None, name="fake-diarizer", revision="fake-revision"):
        self.name, self.revision = name, revision
        self._turns, self._error = list(turns), error
        self.calls = []

    def diarize(self, wav_path, max_speakers, progress):
        self.calls.append((wav_path, max_speakers))
        progress(50.0)
        if self._error:
            raise self._error
        return list(self._turns)
