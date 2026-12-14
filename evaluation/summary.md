# Full-corpus experiment — operational report

| Method | Album | Pages | Pictures | Pages w/ pics | Pics/page | SAM2 | Fallback | Mean SAM score | Mean bg in crops | Mean text in crops | Integrity errors | Runtime |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tier2 | vol-1 | 130 | 107 | 29 | 0.82 | 0 | 107 | — | 0.255 | 0.300 | 0 | 2:30.02 |
| tier2 | vol-2 | 115 | 180 | 39 | 1.57 | 0 | 180 | — | 0.226 | 0.324 | 0 | 2:30.02 |
| hybrid | vol-1 | 130 | 107 | 29 | 0.82 | 107 | 0 | 0.964 | 0.184 | 0.300 | 0 | 3:10.58 |
| hybrid | vol-2 | 115 | 180 | 39 | 1.57 | 180 | 0 | 0.948 | 0.166 | 0.324 | 0 | 3:10.58 |
| grounding | vol-1 | 130 | 182 | 88 | 1.40 | 0 | 182 | — | 0.305 | 0.144 | 0 | 4:09.70 |
| grounding | vol-2 | 115 | 215 | 82 | 1.87 | 0 | 215 | — | 0.260 | 0.241 | 0 | 4:09.70 |

## Consistency

- tier2 vs hybrid: 245 common pages, 0 count mismatches, 0 box mismatches
- tier2 vs grounding: 245 common pages, 140 count mismatches, 117 box mismatches

## Suspicious pages

### tier2 (36 flagged)
- vol-1 p9: text, 7 pictures, 0 errors
- vol-1 p12: text, 6 pictures, 0 errors
- vol-1 p14: text, 6 pictures, 0 errors
- vol-1 p16: text, 6 pictures, 0 errors
- vol-1 p18: text, 3 pictures, 0 errors
- vol-1 p32: text, 3 pictures, 0 errors
- vol-1 p65: text, 6 pictures, 0 errors
- vol-1 p66: text, 8 pictures, 0 errors
- vol-1 p67: text, 6 pictures, 0 errors
- vol-1 p84: text, 6 pictures, 0 errors
- vol-1 p85: text, 7 pictures, 0 errors
- vol-1 p86: text, 8 pictures, 0 errors
- vol-1 p103: text, 7 pictures, 0 errors
- vol-1 p104: text, 6 pictures, 0 errors
- vol-1 p130: text, 6 pictures, 0 errors
- vol-2 p1: text, 9 pictures, 0 errors
- vol-2 p2: text, 8 pictures, 0 errors
- vol-2 p29: text, 7 pictures, 0 errors
- vol-2 p30: text, 6 pictures, 0 errors
- vol-2 p31: text, 9 pictures, 0 errors
- vol-2 p58: text, 8 pictures, 0 errors
- vol-2 p59: text, 9 pictures, 0 errors
- vol-2 p60: text, 6 pictures, 0 errors
- vol-2 p64: text, 3 pictures, 0 errors
- vol-2 p65: text, 11 pictures, 0 errors

### hybrid (36 flagged)
- vol-1 p9: text, 7 pictures, 0 errors
- vol-1 p12: text, 6 pictures, 0 errors
- vol-1 p14: text, 6 pictures, 0 errors
- vol-1 p16: text, 6 pictures, 0 errors
- vol-1 p18: text, 3 pictures, 0 errors
- vol-1 p32: text, 3 pictures, 0 errors
- vol-1 p65: text, 6 pictures, 0 errors
- vol-1 p66: text, 8 pictures, 0 errors
- vol-1 p67: text, 6 pictures, 0 errors
- vol-1 p84: text, 6 pictures, 0 errors
- vol-1 p85: text, 7 pictures, 0 errors
- vol-1 p86: text, 8 pictures, 0 errors
- vol-1 p103: text, 7 pictures, 0 errors
- vol-1 p104: text, 6 pictures, 0 errors
- vol-1 p130: text, 6 pictures, 0 errors
- vol-2 p1: text, 9 pictures, 0 errors
- vol-2 p2: text, 8 pictures, 0 errors
- vol-2 p29: text, 7 pictures, 0 errors
- vol-2 p30: text, 6 pictures, 0 errors
- vol-2 p31: text, 9 pictures, 0 errors
- vol-2 p58: text, 8 pictures, 0 errors
- vol-2 p59: text, 9 pictures, 0 errors
- vol-2 p60: text, 6 pictures, 0 errors
- vol-2 p64: text, 3 pictures, 0 errors
- vol-2 p65: text, 11 pictures, 0 errors

### grounding (33 flagged)
- vol-1 p9: text, 3 pictures, 0 errors
- vol-1 p12: text, 4 pictures, 0 errors
- vol-1 p16: text, 6 pictures, 0 errors
- vol-1 p18: text, 3 pictures, 0 errors
- vol-1 p33: text, 3 pictures, 0 errors
- vol-1 p65: text, 7 pictures, 0 errors
- vol-1 p67: text, 7 pictures, 0 errors
- vol-1 p85: text, 7 pictures, 0 errors
- vol-1 p86: text, 8 pictures, 0 errors
- vol-1 p103: text, 7 pictures, 0 errors
- vol-1 p104: text, 8 pictures, 0 errors
- vol-1 p130: text, 6 pictures, 0 errors
- vol-2 p1: text, 9 pictures, 0 errors
- vol-2 p2: text, 8 pictures, 0 errors
- vol-2 p29: text, 7 pictures, 0 errors
- vol-2 p30: text, 9 pictures, 0 errors
- vol-2 p31: text, 9 pictures, 0 errors
- vol-2 p32: captioned, 9 pictures, 0 errors
- vol-2 p58: text, 8 pictures, 0 errors
- vol-2 p59: text, 9 pictures, 0 errors
- vol-2 p60: text, 5 pictures, 0 errors
- vol-2 p64: text, 3 pictures, 0 errors
- vol-2 p66: text, 7 pictures, 0 errors
- vol-2 p69: text, 4 pictures, 0 errors
- vol-2 p70: text, 6 pictures, 0 errors
