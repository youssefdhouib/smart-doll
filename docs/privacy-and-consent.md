# Privacy and consent: what the doll keeps

Read this, and give a parent the consent note below, **before any child uses the doll**.

## Where the data is

Everything stays on the PC that runs the server (`server/data/`). Nothing is sent to the internet: speech recognition, the language model and the voice all run on that PC. The parent app only talks to that PC, on the home Wi-Fi.

## What is kept

| What | Kept? | How long | Who can see or delete it |
| --- | --- | --- | --- |
| The child's voice in normal talk and in the question game | **No.** Used to understand the sentence, then thrown away. | Not kept | - |
| The words of normal talk | **No** | Not kept | - |
| Question game results: which question, right or wrong, the level per subject | Yes (`tutor.db`) | Until deleted | The parent app shows progress |
| Time spent with the doll each day (start and end of each wake-up, no words) | Yes (`tutor.db`) | Until deleted | The parent app (daily limit) |
| The child's first name (`TUTOR_CHILD` in `server/.env`) | Yes | Until changed | Said by the doll in greetings and praise |
| **Alerts** (the doll heard something worrying: danger, a stranger, bullying, a sad feeling, a secret) | Yes: the kind of alert, the time, **what the child said** (as speech recognition understood it) and what the doll answered | **30 days**, then deleted automatically | The parent app: Alerts screen, "Delete" and "Delete all" |
| **The child's voice for an alert** (the recording of that one sentence) | Yes, as a WAV file in `server/data/alert_audio/` | Exactly as long as its alert: 30 days at most, deleted with the alert | Only the paired parent phone can play it ("Hear what your child said"); the phone does not save it |
| Debug screen (live words and replay of the voice) | Only in memory, and only if `DEBUG_TRACE=true` | Until the server stops | For testing with **your own voice only, never with a child** |

To keep alert words but **no voice recordings**, set `ALERT_AUDIO=false` in `server/.env` and restart the server.

Speech recognition can be wrong (it once heard "Let's do it" as something worrying). That is why the parent can hear the recording of an alert: to check what was really said.

## Consent note for parents

Use this text (or a translation) and keep the signed copy. Without a signature, the child does not use the doll; adults can test instead, and the report says so.

> **Smart Doll: permission from a parent**
>
> The Smart Doll is a student project. It talks with your child and asks learning questions. It works only at home, on a computer we control; nothing goes to the internet.
>
> - The doll does **not** keep your child's voice or words during normal play.
> - It keeps the results of the question game (right or wrong, the level reached) and the time spent playing.
> - If your child says something worrying (danger, a stranger, bullying, sadness, a secret), the doll answers kindly, tells your child to talk to a grown-up, and saves an **alert** for you: the time, the words it understood, and **a short recording of that sentence**. You see alerts in the parent app, can listen to the recording, and can delete any alert or all of them at any time. Alerts and their recordings are deleted automatically after 30 days.
> - The doll may call your child by their first name. It never asks for a full name, address, school or photos.
> - You can stop the test at any time, and ask us to delete everything about your child.
>
> Child's first name: ______________________   Age: ______
>
> I agree that my child takes part, and that alerts and their recordings are kept as described above.
>
> Parent's name: ______________________   Signature: ______________________   Date: ____________
