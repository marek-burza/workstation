#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "accelerate",
#     "librosa",
#     "numpy",
#     "pytest",
#     "silero-vad",
#     "torch",
#     "transformers>=5.4",
#     "typer",
# ]
# ///
# Records a live transcript of the microphone and/or speaker audio to a text file.

import collections
import dataclasses
import enum
import logging
import subprocess  # nosec B404
import threading
import warnings
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Annotated

import numpy as np
import torch
import typer
from silero_vad import load_silero_vad  # type: ignore[import-untyped]
from transformers import CohereAsrForConditionalGeneration, CohereAsrProcessor
from transformers.utils import logging as transformers_logging

warnings.filterwarnings("ignore", message="You are sending unauthenticated requests")
warnings.filterwarnings("ignore", message="`torch.jit.load`", category=FutureWarning)
transformers_logging.set_verbosity_error()
logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
logger = logging.getLogger(__name__)


SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2  # int16 / s16le


class Source(str, enum.Enum):
    MICROPHONE = "microphone"
    SPEAKER = "speaker"
    AUDIO = "audio"


# Only Cohere's Latin-script languages, since text without Latin letters is discarded.
# Cohere has no language detection: audio in another language comes out translated or
# garbled.
class Language(str, enum.Enum):
    GERMAN = "de"
    ENGLISH = "en"
    SPANISH = "es"
    FRENCH = "fr"
    ITALIAN = "it"
    DUTCH = "nl"
    POLISH = "pl"
    PORTUGUESE = "pt"
    VIETNAMESE = "vi"


COHERE_HUGGINGFACE_ID = "CohereLabs/cohere-transcribe-03-2026"
COHERE_REVISION = "d552dadc2922ba6f6c1f994f8db904d52dcaf942"
MAX_NEW_TOKENS = 256


class CohereTranscriber:
    def __init__(
        self,
        model_id: str,
        revision: str,
        device: str,
        dtype: torch.dtype,
        language: Language,
    ) -> None:
        self._device = device
        self._language = language
        self._dtype = dtype
        self._processor = CohereAsrProcessor.from_pretrained(
            model_id, revision=revision
        )
        self._model = CohereAsrForConditionalGeneration.from_pretrained(
            model_id, revision=revision, dtype=dtype, device_map=device
        ).eval()

    @torch.inference_mode()
    def __call__(self, audio: np.ndarray) -> str:
        inputs = self._processor(
            audio,
            sampling_rate=SAMPLE_RATE,
            return_tensors="pt",
            language=self._language.value,
        )
        inputs.to(self._device, dtype=self._dtype)
        outputs = self._model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS)
        return self._processor.decode(outputs, skip_special_tokens=True)[0].strip()


# Decoded text is discarded when Silero never passes SILENT_PEAK, or when its mean stays
# under SILENT_MEAN and the text is SHORT_TEXT_WORDS or fewer.
SILERO_SAMPLES = 512
SILENT_PEAK = 0.2
SILENT_MEAN = 0.1
SHORT_TEXT_WORDS = 2


def has_latin_letter(text: str) -> bool:
    return any(character.isascii() and character.isalpha() for character in text)


def is_plausible(speech: np.ndarray, text: str) -> bool:
    if not len(speech) or speech.max() < SILENT_PEAK:
        return False
    if speech.mean() < SILENT_MEAN and len(text.split()) <= SHORT_TEXT_WORDS:
        return False
    return has_latin_letter(text)


class SpeechGate:
    def __init__(self) -> None:
        self._model = load_silero_vad()

    @torch.inference_mode()
    def speech_probabilities(self, audio: np.ndarray) -> np.ndarray:
        self._model.reset_states()
        usable = len(audio) // SILERO_SAMPLES * SILERO_SAMPLES
        frames = torch.from_numpy(audio[:usable]).split(SILERO_SAMPLES)
        return np.array([float(self._model(frame, SAMPLE_RATE)) for frame in frames])


class GatedTranscriber:
    def __init__(self, transcribe: CohereTranscriber, gate: SpeechGate) -> None:
        self._transcribe = transcribe
        self._gate = gate

    def __call__(self, audio: np.ndarray) -> str:
        text = self._transcribe(audio)
        if text and is_plausible(self._gate.speech_probabilities(audio), text):
            return text
        return ""


def load_transcriber(language: Language) -> GatedTranscriber:
    print("Loading model...")
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
    cohere = CohereTranscriber(
        COHERE_HUGGINGFACE_ID, COHERE_REVISION, device, dtype, language
    )
    return GatedTranscriber(cohere, SpeechGate())


@dataclasses.dataclass
class Device:
    default: bool
    device: str
    name: str


@dataclasses.dataclass
class AudioChunk:
    origin: str
    data: np.ndarray


class TranscriptFile:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.write_text("")

    def add(self, text: str) -> None:
        with open(self._path, "a") as handle:
            handle.write(text + "\n")


"""
Energy-envelope Voice Activity Detection (VAD): it takes frames of audio, decides which
of them carry speech, and hands back one utterance at a time.

A frame is a small fixed-size slice of samples - the unit the VAD looks at one at a time
rather than all at once. At 16 kHz, 20 ms is 320 samples, and every call to feed() takes
exactly that many. 20 ms is the usual choice in speech processing because it matches the
time scale of a phoneme: short enough that speech/silence transitions are caught
quickly, long enough that the RMS energy is stable rather than fooled by individual
waveform peaks. At 10 ms the energy estimate gets noisy; at 40 ms fast transitions start
to slip through.

Two things keep a plain energy test usable, both still inside the energy envelope rather
than reaching for a model: a threshold that rises with the room's noise floor, and
pre-speech padding, so a segment does not begin midway through its first word.

The remaining weakness is inherent to measuring energy: RMS cannot tell speech from any
other sound at the same level, so a slammed door in a quiet room still reaches the
model. SpeechGate catches that after the fact, rather than Silero replacing the RMS
check here: Silero scores quiet or muffled remote voices near zero and would drop whole
sentences of the other party.
"""

FRAME_MS = 20
MIN_SPEECH_MS = 300

# The threshold is a fixed minimum, raised to a multiple of the measured noise floor
# when the room is louder than that allows. Too low for the room and every frame reads
# as speech, so segments only ever end at the cap and the model is handed seconds of
# noise - which it does not return empty for, it hallucinates straight into the
# transcript.
#
# It never drops below MIN_THRESHOLD, and there is one threshold rather than a lower one
# for keeping a segment open. Both were tried: a lower hold level lets a remote voice
# picked up from the speakers bridge the pause between turns, so an utterance runs on
# into the other speaker until the cap cuts it mid-word, and the model loops on exactly
# that audio ("sad, sad, sad, ...") to the end of its token budget.
MIN_THRESHOLD = 0.008
NOISE_MULTIPLE = 3

# The floor follows quiet quickly and loud slowly, which is what keeps a speaker from
# being measured as their own noise. A rolling minimum is wrong: with no pause inside
# the window the minimum climbs into the voice, and the VAD goes deaf mid-sentence.
# Falling fast measures a quiet room almost immediately and lets every gap between words
# drag the estimate back down; rising slowly learns a fan in seconds, while no plausible
# unbroken utterance lifts the floor to its own level.
FLOOR_FALL = 0.25
FLOOR_RISE = 0.002

# A pause only ends a segment once it holds MIN_EMIT_MS of speech; below that the
# segment stays open until LONG_SILENCE_MS, so a fragment joins the utterance next to it
# instead of being decoded alone - the model returns a plausible wrong word for a
# one-word segment.
MIN_SILENCE_MS = 600
MIN_EMIT_MS = 700
LONG_SILENCE_MS = 2000

# A cap rather than a preference: without it, someone talking continuously produces no
# transcript until they pause, and the segment would run past the model's 35 s window.
# Past SOFT_SPEECH_MS the segment ends at the first SHORT_PAUSE_MS pause instead: Cohere
# drops the unfinished trailing phrase of a segment cut mid-sentence.
MAX_SPEECH_MS = 30000
SOFT_SPEECH_MS = 15000
SHORT_PAUSE_MS = 160

# Audio kept from before the threshold was crossed. Word onsets are quiet, so a segment
# that starts at the crossing starts inside its first word, and the model guesses a
# plausible word there.
PAD_MS = 240


class VadAccumulator:
    def __init__(
        self,
        frame_ms: int = FRAME_MS,
        min_silence_ms: int = MIN_SILENCE_MS,
        min_speech_ms: int = MIN_SPEECH_MS,
        min_emit_ms: int = MIN_EMIT_MS,
        long_silence_ms: int = LONG_SILENCE_MS,
        max_speech_ms: int = MAX_SPEECH_MS,
        soft_speech_ms: int = SOFT_SPEECH_MS,
        short_pause_ms: int = SHORT_PAUSE_MS,
    ) -> None:
        self.frame_samples = SAMPLE_RATE * frame_ms // 1000
        self._min_silence_frames = min_silence_ms // frame_ms
        self._min_speech_frames = min_speech_ms // frame_ms
        self._min_emit_frames = min_emit_ms // frame_ms
        self._long_silence_frames = long_silence_ms // frame_ms
        self._short_pause_frames = short_pause_ms // frame_ms
        self._max_speech_samples = int(max_speech_ms / 1000 * SAMPLE_RATE)
        self._soft_speech_samples = int(soft_speech_ms / 1000 * SAMPLE_RATE)
        self._buffer: list[np.ndarray] = []
        self._buffered = 0
        self._speech_frames = 0
        self._silence_frames = 0
        self._in_speech = False
        # Cleared whenever a segment is emitted: its trailing silence is already inside
        # that segment, so padding the next one with it would repeat audio across two
        # lines.
        self._pad: collections.deque[np.ndarray] = collections.deque(
            maxlen=PAD_MS // frame_ms
        )
        self._floor = 0.0
        self.energy = 0.0

    @property
    def threshold(self) -> float:
        return max(MIN_THRESHOLD, self._floor * NOISE_MULTIPLE)

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        energy = float(np.sqrt(np.mean(frame**2)))
        # Measured before the frame is classified, so the floor tracks the room rather
        # than the decision made about it.
        self._observe(energy)
        if energy >= self.threshold:
            if not self._in_speech:
                for held in self._pad:
                    self._append(held)
                self._pad.clear()
                self._in_speech = True
            self._append(frame)
            # Padding must not count here, or the minimum-speech gate is satisfied by
            # silence.
            self._speech_frames += 1
            self._silence_frames = 0
            if self._buffered >= self._max_speech_samples:
                return self.flush()
        elif self._in_speech:
            self._append(frame)
            self._silence_frames += 1
            if self._silence_frames >= self._silence_to_end():
                return self.flush()
        else:
            self._pad.append(frame)
        return None

    def _silence_to_end(self) -> int:
        if self._buffered >= self._soft_speech_samples:
            return self._short_pause_frames
        if self._speech_frames >= self._min_emit_frames:
            return self._min_silence_frames
        return self._long_silence_frames

    def flush(self) -> np.ndarray | None:
        segment: np.ndarray | None = None
        if self._speech_frames >= self._min_speech_frames:
            segment = np.concatenate(self._buffer)
        self._buffer = []
        self._buffered = 0
        self._speech_frames = 0
        self._silence_frames = 0
        self._in_speech = False
        self._pad.clear()
        return segment

    def _append(self, frame: np.ndarray) -> None:
        self._buffer.append(frame)
        self._buffered += len(frame)

    def _observe(self, energy: float) -> None:
        self.energy = energy
        rate = FLOOR_FALL if energy < self._floor else FLOOR_RISE
        self._floor += (energy - self._floor) * rate


def pulse_devices(flag: str) -> list[Device]:
    result = subprocess.run(  # nosec B603 B607
        ["ffmpeg", flag, "pulse"],
        capture_output=True,
        text=True,
        check=False,
    )
    devices = []
    listing = False
    for line in result.stdout.splitlines():
        if line.startswith("Auto-detected"):
            listing = True
            continue
        if listing:
            default = line.startswith("*")
            line = line[2:]
            device = line[: line.index(" ")]
            name = line[line.index("[") + 1 : line.index("]")]
            devices.append(Device(default, device, name))
    return devices


def pulse_sources() -> list[Device]:
    return pulse_devices("-sources")


def pulse_sinks() -> list[Device]:
    return pulse_devices("-sinks")


def default_microphone_device(sources: list[Device], override: int | None) -> str:
    try:
        if override is not None:
            return sources[override].device
        return next(source.device for source in sources if source.default)
    except (IndexError, StopIteration):
        raise RuntimeError(
            "No microphone source found. Specify one with --microphone-device.\n"
            "Run with --list-devices to see available sources."
        ) from None


def default_speaker_device(sources: list[Device], override: int | None) -> str:
    try:
        if override is not None:
            return sources[override].device
        sink = next(sink for sink in pulse_sinks() if sink.default)
        default = f"{sink.device}.monitor"
        return next(s.device for s in sources if s.device == default)
    except (IndexError, StopIteration):
        raise RuntimeError(
            "No monitor source found. Specify one with --speaker-device.\n"
            "Run with --list-devices to see available sources."
        ) from None


def write_transcription(
    transcribe: GatedTranscriber,
    multi_source: bool,
    transcript: TranscriptFile,
    chunk: AudioChunk,
) -> None:
    try:
        text = transcribe(chunk.data)
        if text:
            line = f"[{chunk.origin}] {text}" if multi_source else text
            transcript.add(line)
    except Exception:
        logger.exception("Transcription failed")


def capture_worker(
    device: str,
    origin: str,
    transcription: ThreadPoolExecutor,
    transcribe: GatedTranscriber,
    multi_source: bool,
    transcript: TranscriptFile,
    exit: threading.Event,
    vad: VadAccumulator,
) -> None:
    cmd = [
        "ffmpeg",
        "-loglevel",
        "quiet",
        "-f",
        "pulse",
        "-i",
        device,
        "-f",
        "s16le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "1",
        "pipe:1",
    ]
    frame_bytes = vad.frame_samples * BYTES_PER_SAMPLE
    with subprocess.Popen(  # nosec B603
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:
        assert process.stdout is not None
        try:
            while not exit.is_set():
                raw = process.stdout.read(frame_bytes)
                if not raw:
                    break
                frame = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                segment = vad.feed(frame)
                if segment is not None:
                    transcription.submit(
                        write_transcription,
                        transcribe,
                        multi_source,
                        transcript,
                        AudioChunk(origin, segment),
                    )
            remainder = vad.flush()
            if remainder is not None:
                transcription.submit(
                    write_transcription,
                    transcribe,
                    multi_source,
                    transcript,
                    AudioChunk(origin, remainder),
                )
        finally:
            process.terminate()
            process.wait()


def decode_file(path: Path) -> np.ndarray:
    cmd = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-f",
        "s16le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        "1",
        "pipe:1",
    ]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout  # nosec B603
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def speech_segments(audio: np.ndarray, vad: VadAccumulator) -> list[np.ndarray]:
    segments = []
    for start in range(0, len(audio) - vad.frame_samples + 1, vad.frame_samples):
        segment = vad.feed(audio[start : start + vad.frame_samples])
        if segment is not None:
            segments.append(segment)
    remainder = vad.flush()
    if remainder is not None:
        segments.append(remainder)
    return segments


app = typer.Typer(no_args_is_help=True)

LanguageOption = Annotated[
    Language,
    typer.Option(
        "--language",
        help="Language spoken in the audio. Cohere has no language detection.",
    ),
]


@app.command()
def devices() -> None:
    """List PulseAudio sources, numbered as the device options expect."""
    print(
        "\n".join([f"{i}. {source.name}" for i, source in enumerate(pulse_sources())])
    )


@app.command()
def live(
    source: Annotated[
        Source,
        typer.Option(
            "--source",
            help="What to record: microphone, speaker (loopback) or audio (both).",
        ),
    ] = Source.AUDIO,
    language: LanguageOption = Language.ENGLISH,
    microphone_device: Annotated[
        int | None,
        typer.Option(
            "--microphone-device",
            help="PulseAudio source index for microphone. Auto-detected if not "
            "provided.",
        ),
    ] = None,
    speaker_device: Annotated[
        int | None,
        typer.Option(
            "--speaker-device",
            help="PulseAudio source index for speaker (loopback). Auto-detected if "
            "not provided.",
        ),
    ] = None,
    min_silence_ms: Annotated[
        int,
        typer.Option(
            "--min-silence-ms",
            help="Milliseconds of silence required to end a speech segment.",
        ),
    ] = MIN_SILENCE_MS,
    max_speech_ms: Annotated[
        int,
        typer.Option(
            "--max-speech-ms",
            help="Maximum milliseconds of speech before forcing a speech segment "
            "boundary.",
        ),
    ] = MAX_SPEECH_MS,
    transcript_path: Annotated[
        Path,
        typer.Option(
            "--transcript",
            help="File the transcript is written to, one line per speech segment, "
            "prefixed [local] or [remote] when both are recorded. Truncated on start.",
        ),
    ] = Path("transcript.txt"),
) -> None:
    """Transcribe live audio."""
    sources = pulse_sources()
    exit = threading.Event()

    capture_devices: list[tuple[str, str]] = []
    if source in [Source.MICROPHONE, Source.AUDIO]:
        capture_devices.append(
            ("local", default_microphone_device(sources, microphone_device))
        )
    if source in [Source.SPEAKER, Source.AUDIO]:
        capture_devices.append(
            ("remote", default_speaker_device(sources, speaker_device))
        )

    transcribe = load_transcriber(language)
    transcript = TranscriptFile(transcript_path)
    print("Running... (Ctrl+C to exit)")
    with (
        ThreadPoolExecutor(max_workers=1) as transcription,
        ThreadPoolExecutor(max_workers=len(capture_devices)) as capture,
    ):
        captures = [
            capture.submit(
                capture_worker,
                capture_device,
                origin,
                transcription,
                transcribe,
                len(capture_devices) > 1,
                transcript,
                exit,
                VadAccumulator(
                    min_silence_ms=min_silence_ms, max_speech_ms=max_speech_ms
                ),
            )
            for origin, capture_device in capture_devices
        ]
        try:
            done, _ = wait(captures, return_when=FIRST_EXCEPTION)
            for future in done:
                future.result()
        except KeyboardInterrupt:
            print("\nStopping...")
        finally:
            exit.set()


@app.command()
def recorded(
    recording: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            help="Audio or video file to transcribe, in any format ffmpeg reads.",
        ),
    ],
    transcript_path: Annotated[
        Path,
        typer.Option(
            "--transcript",
            help="File the transcript is written to, one line per speech segment. "
            "Overwritten.",
        ),
    ] = Path("transcript.txt"),
    language: LanguageOption = Language.ENGLISH,
    min_silence_ms: Annotated[
        int,
        typer.Option(
            "--min-silence-ms",
            help="Milliseconds of silence required to end a speech segment.",
        ),
    ] = MIN_SILENCE_MS,
    max_speech_ms: Annotated[
        int,
        typer.Option(
            "--max-speech-ms",
            help="Maximum milliseconds of speech before forcing a speech segment "
            "boundary.",
        ),
    ] = MAX_SPEECH_MS,
) -> None:
    """Transcribe a recording made elsewhere."""
    transcribe = load_transcriber(language)
    print(f"Transcribing {recording}...")
    vad = VadAccumulator(min_silence_ms=min_silence_ms, max_speech_ms=max_speech_ms)
    transcript = TranscriptFile(transcript_path)
    lines = 0
    for segment in speech_segments(decode_file(recording), vad):
        text = transcribe(segment)
        if text:
            transcript.add(text)
            lines += 1
    print(f"Wrote {lines} lines to {transcript_path}")


if __name__ == "__main__":
    app()


# Tests - run with: uv run --with-requirements transcriptor.py pytest transcriptor.py
class TestVadAccumulator:
    _FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 320 samples per 20ms frame

    @staticmethod
    def _speech(amplitude: float = 0.05) -> np.ndarray:
        t = np.arange(TestVadAccumulator._FRAME_SAMPLES) / SAMPLE_RATE
        return (amplitude * np.sin(2 * np.pi * 440 * t)).astype(np.float32)

    @staticmethod
    def _silence() -> np.ndarray:
        return np.zeros(TestVadAccumulator._FRAME_SAMPLES, dtype=np.float32)

    @staticmethod
    def _room(level: float) -> np.ndarray:
        """Steady non-speech at a known RMS, standing in for a fan or an air vent."""
        frame = np.full(TestVadAccumulator._FRAME_SAMPLES, level, dtype=np.float32)
        frame[1::2] = -level
        return frame

    @staticmethod
    def _first(vad: VadAccumulator, frame: np.ndarray, count: int) -> np.ndarray | None:
        for _ in range(count):
            segment = vad.feed(frame)
            if segment is not None:
                return segment
        return None

    def test_silence_only_emits_nothing(self):
        vad = VadAccumulator()
        assert self._first(vad, self._silence(), 200) is None
        assert vad.flush() is None

    def test_speech_then_silence_emits_segment(self):
        vad = VadAccumulator()
        assert self._first(vad, self._speech(), 60) is None
        segment = self._first(vad, self._silence(), 40)
        assert segment is not None
        assert len(segment) >= 60 * self._FRAME_SAMPLES

    def test_short_speech_below_min_is_discarded(self):
        vad = VadAccumulator(min_silence_ms=200, min_speech_ms=500)
        self._first(vad, self._speech(), 5)
        assert self._first(vad, self._silence(), 50) is None

    def test_brief_silence_does_not_split(self):
        vad = VadAccumulator()
        assert self._first(vad, self._speech(), 35) is None
        assert self._first(vad, self._silence(), 10) is None
        assert self._first(vad, self._speech(), 35) is None
        segment = self._first(vad, self._silence(), 40)
        assert segment is not None
        assert len(segment) >= 60 * self._FRAME_SAMPLES

    def test_max_speech_cap_forces_emit(self):
        vad = VadAccumulator(max_speech_ms=1000)
        segment = self._first(vad, self._speech(), 75)
        assert segment is not None
        assert abs(len(segment) - SAMPLE_RATE) < 2 * self._FRAME_SAMPLES

    def test_fragment_waits_for_next_utterance(self):
        vad = VadAccumulator()
        assert self._first(vad, self._speech(), 30) is None
        assert self._first(vad, self._silence(), 40) is None
        assert self._first(vad, self._speech(), 60) is None
        segment = self._first(vad, self._silence(), 40)
        assert segment is not None
        assert len(segment) >= 130 * self._FRAME_SAMPLES

    def test_flush_returns_accumulated_speech(self):
        vad = VadAccumulator()
        self._first(vad, self._speech(), 25)
        segment = vad.flush()
        assert segment is not None
        assert len(segment) == 25 * self._FRAME_SAMPLES

    def test_flush_on_empty_returns_none(self):
        assert VadAccumulator().flush() is None

    def test_segment_starts_before_first_loud_frame(self):
        vad = VadAccumulator()
        self._first(vad, self._silence(), 30)
        self._first(vad, self._speech(), 25)
        segment = vad.flush()
        assert segment is not None
        assert len(segment) == (PAD_MS // FRAME_MS + 25) * self._FRAME_SAMPLES

    def test_padding_is_cleared_on_emit(self):
        vad = VadAccumulator()
        self._first(vad, self._speech(), 60)
        assert self._first(vad, self._silence(), 40) is not None
        self._first(vad, self._speech(), 60)
        segment = vad.flush()
        assert segment is not None
        assert len(segment) == 60 * self._FRAME_SAMPLES

    def test_quiet_voice_after_turn_gap_does_not_extend_segment(self):
        vad = VadAccumulator()
        segment = self._first(vad, self._speech(), 60)
        if segment is None:
            segment = self._first(vad, self._silence(), 10)
        if segment is None:
            segment = self._first(vad, self._speech(0.0106), 750)
        assert segment is not None
        assert len(segment) < 2 * SAMPLE_RATE

    def test_noisy_room_stops_triggering_once_learned(self):
        vad = VadAccumulator()
        learned_after = None
        for index in range(1500):
            vad.feed(self._room(0.02))
            if learned_after is None and vad.threshold > 0.02:
                learned_after = index / 50
        assert learned_after is not None
        assert 0 < learned_after < 15

    def _talk(self, vad: VadAccumulator, phrases: int) -> np.ndarray | None:
        for _ in range(phrases):
            for frame, count in [(self._speech(), 15), (self._silence(), 3)]:
                segment = self._first(vad, frame, count)
                if segment is not None:
                    return segment
        return None

    def test_short_pause_ends_long_speech(self):
        vad = VadAccumulator()
        assert self._talk(vad, 45) is None
        segment = self._first(vad, self._silence(), SHORT_PAUSE_MS // FRAME_MS)
        assert segment is not None
        assert len(segment) >= 45 * 18 * self._FRAME_SAMPLES

    def test_short_pause_keeps_shorter_speech_open(self):
        vad = VadAccumulator()
        assert self._talk(vad, 20) is None
        assert self._first(vad, self._silence(), SHORT_PAUSE_MS // FRAME_MS) is None

    def test_unbroken_speech_does_not_go_deaf(self):
        vad = VadAccumulator()
        kept = 0
        for _ in range(150):
            for frame, count in [(self._speech(), 15), (self._speech(0.011), 5)]:
                for _ in range(count):
                    segment = vad.feed(frame)
                    if segment is not None:
                        kept += len(segment)
        tail = vad.flush()
        if tail is not None:
            kept += len(tail)
        assert kept / SAMPLE_RATE > 58


class TestIsPlausible:
    def test_rejects_segment_without_speech(self):
        assert not is_plausible(np.full(100, 0.1), "Thank you for watching.")

    def test_rejects_empty_segment(self):
        assert not is_plausible(np.array([]), "Thank you.")

    def test_rejects_short_text_over_mostly_silence(self):
        speech = np.zeros(100)
        speech[:3] = 0.9
        assert not is_plausible(speech, "Thank you.")

    def test_keeps_long_text_over_quiet_speech(self):
        speech = np.zeros(100)
        speech[:3] = 0.9
        assert is_plausible(speech, "They're focused on supply chain software.")

    def test_keeps_short_text_over_speech(self):
        assert is_plausible(np.full(100, 0.9), "Okay.")

    def test_rejects_text_without_latin_letters(self):
        assert not is_plausible(np.full(100, 0.9), "好")


class TestSpeechGate:
    def test_silence_has_no_speech(self):
        gate = SpeechGate()
        speech = gate.speech_probabilities(np.zeros(SAMPLE_RATE, dtype=np.float32))
        assert len(speech) == SAMPLE_RATE // SILERO_SAMPLES
        assert speech.max() < SILENT_PEAK


# Frequently used:
#   uv run transcriptor.py live
# Pick devices:
#   uv run transcriptor.py devices
#   uv run transcriptor.py live --microphone-device N --speaker-device M
# Transcribe a file:
#   uv run transcriptor.py recorded recording.m4a --transcript recording.txt
