"""Generate a synthetic wake-word test set with the local Kokoro voices.

    python tools/wake_testset.py --out data/wake_test [--part 1/2]

Nobody is recorded. Half of the voices are for choosing settings (`tune`) and the other
half only for the final score (`test`), so the score is not flattered by the tuning.
"""

from __future__ import annotations

import argparse
import json
import wave
from pathlib import Path

from sam.voice.tts import KokoroTts

VOICES = {
    "tune": ("hf_alpha", "hm_omega", "af_heart", "am_michael", "bf_emma", "am_puck", "if_sara"),
    "test": ("hf_beta", "hm_psi", "af_bella", "am_fenrir", "bm_george", "af_sarah", "em_alex"),
}
SPEEDS = (0.85, 1.15)
# Devanagari gives an Indian pronunciation, Latin letters an American one.
PHRASES = {
    "sam": ("सैम", "Sam"),
    "samriddhi": ("समृद्धि",),
    "hey_samriddhi": ("हे समृद्धि",),
    "baby": ("बेबी", "Baby"),
    "baccha": ("बच्चा",),
    "sunna": ("सुन ना",),
    "suno": ("सुनो",),
}
# Words that sound close to a phrase, but never the phrase itself.
SIMILAR = (
    "समय पर सब सामान समझ कर समेट लो।",
    "The same summer some of them swam past the sand.",
    "समाज में समान अवसर और समर्थन मिलना चाहिए।",
    "I am certain that samples and salmon are sold in the same shop.",
    "वह समृद्ध परिवार का सामान्य सदस्य है।",
    "Maybe the bay beach will be busy, and the baker has bacon.",
    "बचपन में हम बचत करके बाज़ार जाते थे।",
    "The sun sets soon, so send the sunny photos on Sunday.",
    "सुंदर सुबह में सुनहरी धूप और सन्नाटा था।",
    "Someone summed up the exam, and Pam slammed the van door.",
    # Added after the model was seen to hear "Samriddhi" as "somebody".
    "Somebody left the door open, so somebody else has to close it.",
    "Hey, somebody should call them, because somebody is waiting.",
)
TALK = (
    "आज दफ़्तर में बहुत काम था, इसलिए मैं देर से घर पहुँचा।",
    "Could you check whether the train is running late this evening?",
    "हमने कल एक पुरानी फिल्म देखी और सबको बहुत पसंद आई।",
    "I need to buy vegetables, milk, and bread before the shop closes.",
    "परीक्षा अगले महीने है, लेकिन तैयारी अभी अधूरी है।",
    "The weather report says it will rain heavily tomorrow afternoon.",
    "मेरे दोस्त ने नया लैपटॉप खरीदा और उस पर गेम खेल रहा है।",
    "Our team finished the project early and went out for dinner.",
    "डॉक्टर ने कहा कि रोज़ सुबह टहलना सेहत के लिए अच्छा है।",
    "Please put the books back on the shelf when you are done.",
)
# The nicknames are everyday words, so this is how they appear when nobody is calling SAM.
EVERYDAY = (
    ("suno", "अरे भाई, ज़रा मेरी बात सुनो, कल मैच कितने बजे है?"),
    ("baccha", "पड़ोस का बच्चा रोज़ शाम को पार्क में खेलता है।"),
    ("baby", "The baby next door was crying all night long."),
    ("sunna", "मुझे पुराने गाने सुनना बहुत अच्छा लगता है।"),
    ("samriddhi", "देश की सुख और समृद्धि के लिए सबने प्रार्थना की।"),
    ("sam", "Uncle Sam is an old symbol on American posters."),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path("data/models/voice/tts"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--part", default="1/1", help="Do share N of M, to run in parallel.")
    args = parser.parse_args()
    part, parts = (int(n) for n in args.part.split("/"))

    jobs = []
    for split, voices in VOICES.items():
        for number, voice in enumerate(voices):
            for phrase, texts in PHRASES.items():
                for text in texts:
                    jobs += [(split, "phrase", phrase, voice, s, text) for s in SPEEDS]
            for kind, lines in (("similar", SIMILAR), ("talk", TALK)):
                jobs += [(split, kind, "", voice, 1.0, line) for line in lines]
            jobs += [
                (split, "everyday", phrase, voice, 1.0, line)
                for phrase, line in EVERYDAY[number % 2 :: 2]
            ]
    args.out.mkdir(parents=True, exist_ok=True)
    tts = KokoroTts(args.models)
    tts.load()
    rows = []
    for index, (split, kind, phrase, voice, speed, text) in enumerate(jobs):
        if index % parts != part - 1:
            continue
        tts._voice, tts._speed = voice, speed
        clips = list(tts.synthesize(text))
        name = f"{index:04d}.wav"
        with wave.open(str(args.out / name), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(clips[0].sample_rate)
            out.writeframes(b"".join(c.pcm for c in clips))
        rows.append(
            {"file": name, "split": split, "kind": kind, "phrase": phrase, "voice": voice}
            | {"speed": speed, "text": text}
        )
    manifest = args.out / f"manifest_{part}of{parts}.json"
    manifest.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(rows)} clips")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
