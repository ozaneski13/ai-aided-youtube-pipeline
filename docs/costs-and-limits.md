# Costs, limits and known issues

All timings below were measured on one PC: RTX 5080 16 GB, 32 GB RAM, Windows 11, with a game and a browser open
at the same time. [engineering-log.md](engineering-log.md) has the full tables ("Measured on this PC"). Other
hardware or other models change them: [hardware-and-model-choices.md](hardware-and-model-choices.md).

## Machine time

About 45 to 55 minutes per new episode: speech 4 to 5 min, stills about 10, clips 25 to 35, the rest about 5. Three
episodes take about 2.5 to 3 hours. Clips are the largest part: about 63 seconds of compute per second of motion.
The visual check adds 3.5 to 14 minutes per episode when it has remakes to do.

## Electricity

Not measured. As a rough estimate, if the PC draws 400 to 500 W under this load (an assumption), 3 hours a day is
about 1.2 to 1.5 kWh a day, roughly 40 kWh a month. Multiply by your electricity price.

## The story AI (Claude in this project)

One story-task run (two drafts: a week of cards plus a day, or two days) used 117k to 154k tokens and 4 to 9 minutes.
A week of story (five runs) used about 2 % of the weekly usage limit of the subscription it ran on, about 0.4 % per
run. The pipeline itself makes no paid API calls; YouTube's API is free within its quota
([youtube-setup.md](youtube-setup.md)). With another AI the cost depends on that provider: [story-ai.md](story-ai.md).

## Known issues and limits

- **Visual defects reach YouTube.** The local judge (Qwen3.5-4B) caught about two thirds of *obvious* defects
  in a labelled test set (10 of 15) and flagged 15 % of clean images. So roughly one obvious defect in three gets
  through: extra fingers, a duplicated head, an object that morphs. On clips it errs the other way: about one clip
  in three lost its motion to a false flag. A stronger judge (Claude, blind, 13 of 15) was measured but not wired in.
- **Hands, text and particles.** The image model misspells longer words, so readable text is kept out of pictures.
  Prompts that ask for hands doing things, and motion that does not start from what the still shows, fail most
  often. `series/vows/story/prompt_rules.md` collects what worked.
- **Turkish voices** are designed per language and were judged acceptable, not great. The speech check transcribes
  every line, but nobody listens to every episode.
- **Reach.** The example channel got very little: a few to 20 people per episode in the Shorts feed, many swiping
  away in the first seconds. The opening hook and curiosity titles were added in response; their effect was not
  measured yet. Automation does not solve distribution.
- **Not verified:** where YouTube shows an API-set cover for a Short, whether hashtags change reach, auto-dubbing on
  long videos, a real power cut during an upload (covered by tests, not observed).
- **Windows only**, and the scheduled task needs you logged on.

Policies (AI disclosure, monetization, music, community guidelines) and model licenses:
[licenses-and-policy.md](licenses-and-policy.md).
