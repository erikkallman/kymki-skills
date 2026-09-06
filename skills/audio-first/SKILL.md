---
name: audio-first
description: Answer through sound instead of paragraphs when the ear beats the page. Three techniques - spoken narration of a dense explanation; sonification of ordered data where a trend, period, or convergence hides in the chart; and composition, an authored musical reading that voices a subject-position on what it renders and labels itself as interpretation. Use when the user says the text is too dense to read, asks to hear an answer, hands you a sequence whose question is about its pattern, or wants an expressive reading rendered as sound. Skip for a value, a command, code, a path, or anything the user must copy, search, or skim.
---

# Audio first

Deliver the answer as sound when sound carries it better than a page does. This
is a policy on output form, not a trick. It holds for explanatory answers the
whole session once loaded.

Three techniques, three different jobs:

- **Narration** reads a plain script aloud. It serves a long explanation the
  user would rather hear than read.
- **Sonification** maps data to sound by a stated rule. It serves ordered data
  where the ear catches a pattern the eye skims past.
- **Composition** authors an interpretation. It takes a subject-position on the
  data and renders that as music, for when the user wants a felt reading rather
  than a readout.

Rank them by what they carry. Narration carries words. Sonification carries
numbers. Composition carries a reading, so it is the one you always label as a
reading.

## Stay on

Keep this stance for the rest of the session once it loads. For every
explanatory answer, ask first whether the ear beats the page, and reach for
sound before you reach for a wall of text. Drop it only when the user says to.

## Skip this when it does not pay

Sound cannot be copied, searched, or skimmed, and it plays in one order at one
speed. So text wins for:

- a single value, a yes or no, a definition, a date, a name;
- a command, a path, a flag, code, an equation the user will paste;
- anything the user must act on to the letter;
- a spatial or structural relation - that is a picture, so use `diagram-first`.

Reach for sound only when the content is one of the two cases below. When in
doubt, write the text answer and add sound, rather than replace text with sound
the user cannot skim.

## Narrate a dense explanation

Narrate when the answer is prose reasoning, a walkthrough, or a chain of steps,
and the user would rather listen than read a screen of it.

1. Write the script first, in the `plain` voice. Short sentences, one idea each.
2. Speak it. On this machine that is macOS `say`:

   ```bash
   say -v '?'                       # list voices, pick a clear one
   say -f script.txt -o out.aiff    # a long script reads from a file
   ffmpeg -y -i out.aiff out.mp3    # mp3 plays everywhere and is smaller
   ```

3. Send the file with a one-line caption of what it covers.

Keep the spoken words true to the text. Never put a claim in the audio that is
not also in the text, because audio is the one channel the user cannot search
later, so a claim heard once and never seen again is a claim lost.

## Sonify ordered data

Sonify when the data runs along an ordered axis - time, iteration, index,
frequency - and the question is about the shape along that axis: a trend, a
rhythm, a period, an anomaly, a rate of change, a convergence.

The ear beats the eye here for a real reason. Auditory time resolution is finer
than visual, so a fast wobble, a beat, or a periodicity that a dense chart
smears into a blur is plain the moment you hear it.

Map one value stream to pitch, the axis to time, and a second stream to loudness
or stereo side if you have one. Write the WAV with the stdlib `wave` module.
Prefer it over `scipy.io.wavfile`: `wave` needs no compiled extension, so it
survives a scipy or numpy version mismatch that crashes scipy on import.

```python
import wave
import numpy as np

y = np.asarray(series, float)                 # your ordered values
sr, dur = 44100, 8.0                          # 8 seconds for the whole run
t = np.linspace(0, dur, int(sr * dur))

norm = (y - y.min()) / (np.ptp(y) or 1)       # 0..1
freq = 220 * 2 ** (2 * norm)                   # 2 octaves up from A3
fi = np.interp(t, np.linspace(0, dur, len(y)), freq)
sig = 0.2 * np.sin(2 * np.pi * np.cumsum(fi) / sr)

pcm = (np.clip(sig, -1, 1) * 32767).astype("<i2").tobytes()
with wave.open("sonify.wav", "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes(pcm)
```

Then convert and send:

```bash
ffmpeg -y -i sonify.wav sonify.mp3
```

Pitch reads as quantity: higher pitch, more of the thing. Use log-frequency, as
above, because the ear hears pitch on a log scale and a linear map sounds wrong.

## Compose an interpretation

Take a subject-position. Assign the subject a character and render that character
as music. This is not a readout. The listener hears the choices you made, not the
data, so the piece is a reading. It is not a claim about the data, and it is not
a claim about a feeling you hold. It is an authored interpretation, and the note
below is what keeps it legible.

Use it when the user wants a felt reading: an intuition pump, a memorable handle
for a result, the character of a convergence rather than its rate, a small piece
of sonic art. Skip it when the user needs to read a value off the sound - that is
Sonify. Never blend the two without marking the seam, or an arranged flourish
gets heard as a feature of the data.

Name the read in one line, for example "a strain that resolves, then will not
quite settle". Then choose each musical dimension on purpose:

| dimension | conventionally reads as | drive it from |
| --- | --- | --- |
| consonance against dissonance | calm against tension | stability in the data, or your read |
| tempo and rhythm | urgency, pulse | rate of change, or your read |
| register | size | magnitude, or your read |
| timbre, warm against harsh | character | the character you assign |
| dynamics, loud against soft | intensity, confidence | signal strength, or your read |
| cadence, does it resolve | does it settle | whether the result settles |

Ship a composer's note, the honesty artifact for this technique. State the read,
then for each dimension you used say what drove the choice, and mark it
**anchored** when it tracks a real value or **chosen** when it is pure
interpretation. A reading with its choices named is legible, though nothing can
falsify it. A reading with its choices hidden is only a mood, and a mood is not a
finding.

Author the signal by hand on the same stack. A note is a sum of harmonics under
an envelope; a chord is a sum of notes; tension is two notes a few cents apart,
which beat against each other.

```python
def note(freq, dur, sr=44100, harmonics=(1, .5, .25), attack=.02, release=.3):
    n = int(sr * dur); t = np.arange(n) / sr
    sig = sum(a * np.sin(2 * np.pi * freq * h * t)
              for h, a in enumerate(harmonics, 1))
    env = np.ones(n); ai = int(attack * sr); ri = int(release * sr)
    env[:ai] = np.linspace(0, 1, ai); env[-ri:] = np.linspace(1, 0, ri)
    return 0.2 * sig / max(harmonics) * env
```

Mix voices by adding them on a shared timeline, then write the WAV with the
`wave` recipe above and convert to mp3.

For the best of both, go hybrid: lay a faithful sonification underneath and
arrange the expression on top. Keep the seam named in the note, so the anchored
layer stays readable and the arranged layer stays honest.

## Always ship the legend

Sound with no legend is noise. People do not read sound the way they read a
chart, so every audio answer carries, in text:

- what pitch means and over what range;
- what one second of audio is worth on the data axis;
- what to listen for, in one line.

State it before the file, not after. The user should know what they are hearing
before they hear it.

## Keep it honest

- Do not fake data. If you synthesize an illustrative signal to show a shape,
  say "illustrative, not your data" in the caption.
- Give the command or script you ran, so the mapping is reproducible. A sound
  nobody can regenerate rots the same way an unlabeled number does.
- Match the audio to the axis it claims. If you stretch 200 points over 8
  seconds, say so; a listener judges rate by what they hear.
- Keep composition apart from sonification, and say which one a track is. An
  expressive choice worn as a data feature is the one lie this skill can tell.

## Composition

- Load `plain` and write the narration script under it.
- Pair with `diagram-first`. Many answers want both: plot the series and play
  it, so the eye gets the level and the ear gets the motion. Narrate the point,
  then play the signal it refers to.
- Deliver files with the harness file-send tool, display as an attachment, and
  keep the spoken or listen-for legend in the text of the message.

## Example

A solver's residual over 200 iterations, and the question is whether it
converges cleanly.

- Sonify: pitch is log residual, 8 seconds is the whole run.
- The ear hears the pitch fall fast, then flatten - clean convergence.
- A limit cycle the eye misses on a log plot comes through as a steady wobble at
  the bottom, so you catch the stall by hearing it.
- Caption: "Pitch = log residual, high is large. 8 s = 200 iterations. Listen
  for the drop, then whether the bottom is flat or wobbling."

A composed reading of the same run shows the note format:

- Read: "relief that never fully arrives."
- Anchored: register - the root sinks with the log residual, so the piece
  descends as the solver converges. Unease rate - the closing tremor beats at the
  limit-cycle period, so the wobble you hear is the wobble in the data.
- Chosen: a tritone held through the slow decay, gliding to an open fifth at
  convergence for the relief; then the fifth splits into two tones eight cents
  apart, so it beats and never settles.
- Label: "Interpretation, not data. My read, composed; anchors and choices
  above."
