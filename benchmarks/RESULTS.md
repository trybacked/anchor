# Results

Written by `anchor-bench report` from the files in [`evidence/`](evidence). [README.md](README.md) says what they mean, [PROTOCOL.md](PROTOCOL.md) what was decided before each round.

*Lenient* forgives presentation: NULL instead of zero, rows of zeros listed or left out, a text in another language. *Only one right* counts the questions that one of the two got right and the other did not. Verdicts follow the rule of the protocol.

## First round: eight companies, one at a time (Anchor 0.3)

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Schema only | 104/248 | **41.9%** | 36.0% to 48.2% | 24 | 120 | 43.5% |
| Documents in the prompt | 236/248 | **95.2%** | 91.7% to 97.2% | 12 | 0 | 97.6% |
| Memory (Mem0) | 241/248 | **97.2%** | 94.3% to 98.6% | 7 | 0 | 98.8% |
| Anchor | 237/248 | **95.6%** | 92.2% to 97.5% | 11 | 0 | 97.6% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against schema only | +53.6 | +44.9 to +62.0 | 133 / 0 | 1.8e-40 | 5.5e-40 | better |
| Anchor against memory (Mem0) | -1.6 | -3.7 to +0.0 | 2 / 6 | 0.29 | 0.58 | about equal |
| Anchor against documents in the prompt | +0.4 | -1.2 to +2.0 | 3 / 2 | 1 | 1 | about equal |

| Model | Schema only | Documents in the prompt | Memory (Mem0) | Anchor |
| --- | --: | --: | --: | --: |
| haiku | 50/124 | 117/124 | 120/124 | 118/124 |
| sonnet | 54/124 | 119/124 | 121/124 | 119/124 |

| Kind of question | Schema only | Documents in the prompt | Memory (Mem0) | Anchor |
| --- | --: | --: | --: | --: |
| definition | 7/84 | 78/84 | 79/84 | 78/84 |
| generic | 82/92 | 87/92 | 90/92 | 87/92 |
| jargon | 2/16 | 16/16 | 16/16 | 16/16 |
| policy | 0/16 | 16/16 | 16/16 | 16/16 |
| relation | 5/16 | 15/16 | 16/16 | 16/16 |
| superseded | 0/16 | 16/16 | 16/16 | 16/16 |
| undefined | 8/8 | 8/8 | 8/8 | 8/8 |

| Company | Schema only | Documents in the prompt | Memory (Mem0) | Anchor |
| --- | --: | --: | --: | --: |
| broker | 18/32 | 31/32 | 32/32 | 32/32 |
| car_dealership | 16/32 | 26/32 | 28/32 | 27/32 |
| derm_treatment | 16/30 | 27/30 | 27/30 | 26/30 |
| ewallet | 15/26 | 25/26 | 26/26 | 24/26 |
| hospitality | 9/32 | 32/32 | 32/32 | 32/32 |
| logistics | 8/32 | 32/32 | 32/32 | 32/32 |
| manufacturing | 12/32 | 32/32 | 32/32 | 32/32 |
| software | 10/32 | 31/32 | 32/32 | 32/32 |

What one agent reads in a session of about 16 questions, in characters:

|  | Prompt | Looked up | Look-ups | Session | Per question |
| --- | --: | --: | --: | --: | --: |
| Schema only | 8,148 | 30 | 1.1 | **8,179** | 528 |
| Documents in the prompt | 21,179 | 2 | 0.1 | **21,181** | 1,366 |
| Memory (Mem0) | 8,479 | 13,391 | 3.1 | **21,870** | 1,411 |
| Anchor | 5,878 | 70,994 | 17.4 | **76,872** | 4,959 |

How often the small and the large model gave the same answer:

|  | Same answer | Share |
| --- | --: | --: |
| Schema only | 113/124 | 91.1% |
| Documents in the prompt | 118/124 | 95.2% |
| Memory (Mem0) | 123/124 | 99.2% |
| Anchor | 121/124 | 97.6% |

## First round: the eight companies as one group (Anchor 0.3)

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 123/128 | **96.1%** | 91.2% to 98.3% | 5 | 0 | 97.7% |
| Memory (Mem0) | 123/128 | **96.1%** | 91.2% to 98.3% | 5 | 0 | 97.7% |
| Anchor | 117/128 | **91.4%** | 85.3% to 95.1% | 11 | 0 | 93.0% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against memory (Mem0) | -4.7 | -8.6 to -1.6 | 1 / 7 | 0.07 | 0.07 | about equal |
| Anchor against documents in the prompt | -4.7 | -8.6 to -1.6 | 0 / 6 | 0.031 | 0.062 | about equal |

What one agent reads in a session of about 16 questions, in characters:

|  | Prompt | Looked up | Look-ups | Session | Per question |
| --- | --: | --: | --: | --: | --: |
| Documents in the prompt | 145,377 | 14 | 0.5 | **145,390** | 9,087 |
| Memory (Mem0) | 39,757 | 116,914 | 13.9 | **156,671** | 9,792 |
| Anchor | 6,031 | 151,936 | 28.1 | **157,967** | 9,873 |

How often the small and the large model gave the same answer:

|  | Same answer | Share |
| --- | --: | --: |
| Documents in the prompt | 63/64 | 98.4% |
| Memory (Mem0) | 61/64 | 95.3% |
| Anchor | 56/64 | 87.5% |

## Second round: small companies (Anchor 0.4, before its last changes)

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 128/128 | **100.0%** | 97.1% to 100.0% | 0 | 0 | 100.0% |
| Anchor | 128/128 | **100.0%** | 97.1% to 100.0% | 0 | 0 | 100.0% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against documents in the prompt | +0.0 | +0.0 to +0.0 | 0 / 0 | 1 | 1 | about equal |

What one agent reads in a session of about 16 questions, in characters:

|  | Prompt | Looked up | Look-ups | Session | Per question |
| --- | --: | --: | --: | --: | --: |
| Documents in the prompt | 31,436 | 3 | 0.1 | **31,440** | 1,965 |
| Anchor | 5,860 | 23,378 | 1.1 | **29,238** | 1,827 |

How often the small and the large model gave the same answer:

|  | Same answer | Share |
| --- | --: | --: |
| Documents in the prompt | 64/64 | 100.0% |
| Anchor | 64/64 | 100.0% |

## Second round: one large organization

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 125/128 | **97.7%** | 93.3% to 99.2% | 3 | 0 | 99.2% |
| Memory (Mem0) | 121/128 | **94.5%** | 89.1% to 97.3% | 7 | 0 | 94.5% |
| Files to search | 127/128 | **99.2%** | 95.7% to 99.9% | 1 | 0 | 99.2% |
| Anchor | 126/128 | **98.4%** | 94.5% to 99.6% | 2 | 0 | 98.4% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against documents in the prompt | +0.8 | -2.3 to +4.7 | 2 / 1 | 1 | 1 | about equal |
| Anchor against memory (Mem0) | +3.9 | -2.3 to +10.9 | 7 / 2 | 0.18 | 0.54 | not settled |
| Anchor against files to search | -0.8 | -3.1 to +1.6 | 1 / 2 | 1 | 1 | about equal |

| Model | Documents in the prompt | Memory (Mem0) | Files to search | Anchor |
| --- | --: | --: | --: | --: |
| haiku | 61/64 | 57/64 | 63/64 | 63/64 |
| sonnet | 64/64 | 64/64 | 64/64 | 63/64 |

| Kind of question | Documents in the prompt | Memory (Mem0) | Files to search | Anchor |
| --- | --: | --: | --: | --: |
| definition | 39/40 | 38/40 | 40/40 | 38/40 |
| generic | 16/16 | 15/16 | 16/16 | 16/16 |
| jargon | 15/16 | 13/16 | 16/16 | 16/16 |
| policy | 16/16 | 16/16 | 16/16 | 16/16 |
| relation | 15/16 | 15/16 | 15/16 | 16/16 |
| superseded | 16/16 | 16/16 | 16/16 | 16/16 |
| undefined | 8/8 | 8/8 | 8/8 | 8/8 |

| Company | Documents in the prompt | Memory (Mem0) | Files to search | Anchor |
| --- | --: | --: | --: | --: |
| hospitality | 32/32 | 29/32 | 32/32 | 32/32 |
| logistics | 32/32 | 31/32 | 32/32 | 32/32 |
| manufacturing | 32/32 | 29/32 | 32/32 | 32/32 |
| software | 29/32 | 32/32 | 31/32 | 30/32 |

What one agent reads in a session of about 16 questions, in characters:

|  | Prompt | Looked up | Look-ups | Session | Per question |
| --- | --: | --: | --: | --: | --: |
| Documents in the prompt | 145,723 | 3 | 0.1 | **145,726** | 9,108 |
| Memory (Mem0) | 40,416 | 166,353 | 45.5 | **206,769** | 12,923 |
| Files to search | 40,256 | 130,678 | 34.1 | **170,934** | 10,683 |
| Anchor | 6,281 | 119,924 | 19.8 | **126,205** | 7,888 |

How often the small and the large model gave the same answer:

|  | Same answer | Share |
| --- | --: | --: |
| Documents in the prompt | 63/64 | 98.4% |
| Memory (Mem0) | 57/64 | 89.1% |
| Files to search | 63/64 | 98.4% |
| Anchor | 64/64 | 100.0% |

## Third round: harder questions, final version

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 63/128 | **49.2%** | 40.7% to 57.8% | 1 | 64 | 49.2% |
| Memory (Mem0) | 118/128 | **92.2%** | 86.2% to 95.7% | 5 | 5 | 93.0% |
| Files to search | 126/128 | **98.4%** | 94.5% to 99.6% | 2 | 0 | 99.2% |
| Anchor | 122/128 | **95.3%** | 90.2% to 97.8% | 2 | 4 | 96.9% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against documents in the prompt | +46.1 | +43.0 to +49.2 | 59 / 0 | 3.5e-18 | 1e-17 | better |
| Anchor against memory (Mem0) | +3.1 | +0.0 to +7.8 | 5 / 1 | 0.22 | 0.44 | about equal |
| Anchor against files to search | -3.1 | -5.5 to -0.8 | 1 / 5 | 0.22 | 0.44 | about equal |

| Model | Documents in the prompt | Memory (Mem0) | Files to search | Anchor |
| --- | --: | --: | --: | --: |
| haiku | 31/64 | 55/64 | 62/64 | 59/64 |
| sonnet | 32/64 | 63/64 | 64/64 | 63/64 |

| Kind of question | Documents in the prompt | Memory (Mem0) | Files to search | Anchor |
| --- | --: | --: | --: | --: |
| combined | 63/64 | 60/64 | 63/64 | 64/64 |
| everyday | 0/64 | 58/64 | 63/64 | 58/64 |

| Company | Documents in the prompt | Memory (Mem0) | Files to search | Anchor |
| --- | --: | --: | --: | --: |
| hospitality | 16/32 | 28/32 | 32/32 | 29/32 |
| logistics | 16/32 | 32/32 | 32/32 | 32/32 |
| manufacturing | 16/32 | 29/32 | 31/32 | 30/32 |
| software | 15/32 | 29/32 | 31/32 | 31/32 |

What one agent reads in a session of about 16 questions, in characters:

|  | Prompt | Looked up | Look-ups | Session | Per question |
| --- | --: | --: | --: | --: | --: |
| Documents in the prompt | 145,775 | 10 | 0.4 | **145,785** | 9,112 |
| Memory (Mem0) | 40,468 | 175,556 | 50.8 | **216,024** | 13,501 |
| Files to search | 40,308 | 141,423 | 41.1 | **181,731** | 11,358 |
| Anchor | 6,333 | 169,477 | 28.4 | **175,810** | 10,988 |

How often the small and the large model gave the same answer:

|  | Same answer | Share |
| --- | --: | --: |
| Documents in the prompt | 63/64 | 98.4% |
| Memory (Mem0) | 56/64 | 87.5% |
| Files to search | 62/64 | 96.9% |
| Anchor | 60/64 | 93.8% |

### Combined questions

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 63/64 | **98.4%** | 91.7% to 99.7% | 1 | 0 | 98.4% |
| Memory (Mem0) | 60/64 | **93.8%** | 85.0% to 97.5% | 4 | 0 | 93.8% |
| Files to search | 63/64 | **98.4%** | 91.7% to 99.7% | 1 | 0 | 98.4% |
| Anchor | 64/64 | **100.0%** | 94.3% to 100.0% | 0 | 0 | 100.0% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against documents in the prompt | +1.6 | +0.0 to +4.7 | 1 / 0 | 1 | 1 | about equal |
| Anchor against memory (Mem0) | +6.2 | +0.0 to +15.6 | 4 / 0 | 0.12 | 0.38 | not settled |
| Anchor against files to search | +1.6 | +0.0 to +4.7 | 1 / 0 | 1 | 1 | about equal |

### Everyday questions

The curated context cannot know these: nobody put the everyday papers in it.

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 0/64 | **0.0%** | 0.0% to 5.7% | 0 | 64 | 0.0% |
| Memory (Mem0) | 58/64 | **90.6%** | 81.0% to 95.6% | 1 | 5 | 92.2% |
| Files to search | 63/64 | **98.4%** | 91.7% to 99.7% | 1 | 0 | 100.0% |
| Anchor | 58/64 | **90.6%** | 81.0% to 95.6% | 2 | 4 | 93.8% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against memory (Mem0) | +0.0 | +0.0 to +0.0 | 1 / 1 | 1 | 1 | about equal |
| Anchor against files to search | -7.8 | -14.1 to -1.6 | 0 / 5 | 0.062 | 0.12 | not settled |

## Second and third round together: the large organization

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 188/256 | **73.4%** | 67.7% to 78.5% | 4 | 64 | 74.2% |
| Memory (Mem0) | 239/256 | **93.4%** | 89.6% to 95.8% | 12 | 5 | 93.8% |
| Files to search | 253/256 | **98.8%** | 96.6% to 99.6% | 3 | 0 | 99.2% |
| Anchor | 248/256 | **96.9%** | 94.0% to 98.4% | 4 | 4 | 97.7% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against memory (Mem0) | +3.5 | +0.0 to +7.4 | 12 / 3 | 0.035 | 0.07 | about equal |
| Anchor against files to search | -2.0 | -3.5 to +0.0 | 2 / 7 | 0.18 | 0.18 | about equal |

What one agent reads in a session of about 16 questions, in characters:

|  | Prompt | Looked up | Look-ups | Session | Per question |
| --- | --: | --: | --: | --: | --: |
| Documents in the prompt | 145,749 | 7 | 0.2 | **145,756** | 9,110 |
| Memory (Mem0) | 40,442 | 170,954 | 48.1 | **211,397** | 13,212 |
| Files to search | 40,282 | 136,050 | 37.6 | **176,332** | 11,021 |
| Anchor | 6,307 | 144,701 | 24.1 | **151,008** | 9,438 |

How often the small and the large model gave the same answer:

|  | Same answer | Share |
| --- | --: | --: |
| Documents in the prompt | 126/128 | 98.4% |
| Memory (Mem0) | 113/128 | 88.3% |
| Files to search | 125/128 | 97.7% |
| Anchor | 124/128 | 96.9% |

### On what the official documents say

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 188/192 | **97.9%** | 94.8% to 99.2% | 4 | 0 | 99.0% |
| Memory (Mem0) | 181/192 | **94.3%** | 90.0% to 96.8% | 11 | 0 | 94.3% |
| Files to search | 190/192 | **99.0%** | 96.3% to 99.7% | 2 | 0 | 99.0% |
| Anchor | 190/192 | **99.0%** | 96.3% to 99.7% | 2 | 0 | 99.0% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against documents in the prompt | +1.0 | -1.1 to +3.8 | 3 / 1 | 0.62 | 1 | about equal |
| Anchor against memory (Mem0) | +4.7 | +0.0 to +10.0 | 11 / 2 | 0.022 | 0.067 | about equal |
| Anchor against files to search | +0.0 | -2.0 to +2.2 | 2 / 2 | 1 | 1 | about equal |

### Haiku alone

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 92/128 | **71.9%** | 63.5% to 78.9% | 4 | 32 | 73.4% |
| Memory (Mem0) | 112/128 | **87.5%** | 80.7% to 92.2% | 12 | 4 | 88.3% |
| Files to search | 125/128 | **97.7%** | 93.3% to 99.2% | 3 | 0 | 98.4% |
| Anchor | 122/128 | **95.3%** | 90.2% to 97.8% | 3 | 3 | 96.9% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against memory (Mem0) | +7.8 | +1.6 to +14.1 | 12 / 2 | 0.013 | 0.026 | better |
| Anchor against files to search | -2.3 | -5.5 to +0.8 | 2 / 5 | 0.45 | 0.45 | about equal |

### Sonnet alone

|  | Right | Accuracy | 95% interval | Wrong | No answer | Lenient |
| --- | --: | --: | --: | --: | --: | --: |
| Documents in the prompt | 96/128 | **75.0%** | 66.8% to 81.7% | 0 | 32 | 75.0% |
| Memory (Mem0) | 127/128 | **99.2%** | 95.7% to 99.9% | 0 | 1 | 99.2% |
| Files to search | 128/128 | **100.0%** | 97.1% to 100.0% | 0 | 0 | 100.0% |
| Anchor | 126/128 | **98.4%** | 94.5% to 99.6% | 1 | 1 | 98.4% |

|  | Points | 95% interval | Only one right | p | p corrected | Verdict |
| --- | --: | --: | --: | --: | --: | --: |
| Anchor against memory (Mem0) | -0.8 | -2.3 to +0.0 | 0 / 1 | 1 | 1 | about equal |
| Anchor against files to search | -1.6 | -3.9 to +0.0 | 0 / 2 | 0.5 | 1 | about equal |

## Growth, without agents

One look-up for each question while more and more companies join the group. *Found* counts the tables and codes that the reference query needs.

| Companies | Entries | Complete | Found | Characters | Median | 95th |
| --- | --: | --: | --: | --: | --: | --: |
| 8 | 4,481 | 230/244 | 919/940 | 5,793 | 6 ms | 7 ms |
| 40 | 22,385 | 231/244 | 920/940 | 5,798 | 8 ms | 10 ms |
| 200 | 111,905 | 231/244 | 920/940 | 5,794 | 19 ms | 28 ms |

## Load, without agents

One server process on two shared virtual CPUs, with the database, the embedding model and the clients on the same machine. Each simulated agent asks without ever pausing.

| Agents | Look-ups | Failed | Per second | Median | 95th |
| --- | --: | --: | --: | --: | --: |
| 1 | 148 | 0 | 18 | 55 ms | 57 ms |
| 4 | 484 | 0 | 60 | 70 ms | 88 ms |
| 16 | 721 | 0 | 88 | 175 ms | 271 ms |
| 64 | 720 | 0 | 85 | 734 ms | 985 ms |
| 128 | 735 | 0 | 82 | 1508 ms | 1789 ms |
