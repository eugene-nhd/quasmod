# T28 slice ownership

T27 matched active keys and voice starts by track, age and an empty pointer to a lock table.
Those checks did not establish which key owned the note. An unlocked note could arrive first.
The recorder also kept a pending list. Both lists and the note pointer cache are gone.

OS 1.11 forwards KeyboardView argument eight to the ninth argument of 0x40121ad2.
The full argument is copied into the event at offset 60, then into the live note at offset 100.
The recorder receives the signed low byte through message offset 21 and 0x40045188 argument ten.
The composer checks these copies against the original instructions before building the image.

The key wrapper uses upper bits 0xd34c, then the track and a one-based slice from 1 through 64.
Normal keys keep -1. The voice hook rejects non-key sources, mismatched tracks, malformed
tags, releases and pre-existing lock tables. It applies the standard SLCE raw value with the
same parameter writer as T27. The recorder reads the low byte and locks stock's selected step.
Neither hook writes to the base sound. No new firmware patch sites are needed.

The slicemode gate checks both orders using two 108-byte records in guest scratch memory and a
held key's actual voice, without advancing the frame counter between calls. It observes the
arguments to 0x400db072. Separate panel and playback tests check the outgoing note-on frames.
This is a slice selection guarantee. Stock decides how many notes get a voice at a given instant.
O-17 remains open for mode persistence only.
