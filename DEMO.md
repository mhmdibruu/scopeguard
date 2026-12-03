# DEMO.md: stage rehearsal script (option A)

**Option A:** onboard **Bloom & Co** live to show onboarding, then use the pre-seeded
**FreshBake** (which has real sprint progress) for the voice demo.
The live part takes about 7 minutes and leaves the rest of the 20-minute slot for the story and Q&A.

## 30 minutes before

- [ ] Laptop on power, notifications off, browser zoom 110%, **headphones or a good speaker away from the mic**
- [ ] `python -m app.seed --reset`, then start the server (no `--reload`)
- [ ] **Warm up the LLM:** open the FreshBake client page, start a conversation, ask one question, end it, then `--reset` again (the first call is about 3× slower)
- [ ] Windows ready, side by side:
  - **Left:** agency dashboard `/agency/northwind`
  - **Right:** FreshBake client link (copy it from the dashboard: Copy link)
  - Second tab: `/agency/harbor`
- [ ] `app/web/samples/Bloom_Florist_SOW.pdf` sitting on the desktop for drag and drop
- [ ] Mic permission already granted for the site (click Start once, allow, End)
- [ ] Don't run the test scripts after the reset (they create Change Orders)

## The script

| # | Do | Say (roughly) | Expect |
|---|---|---|---|
| 1 | Left: **+ New project** → drop the Bloom PDF → **Read the SOW** | "An agency signs a new client. They upload the Statement of Work…" | about 2 s of canary "Reading your SOW…", then 5 included and 3 excluded items |
| 2 | **Save project** → point at the link → **Back to dashboard** | "…check what the AI pulled out, and get a private link for the client. No logins, like a Google Docs share link." | the link appears |
| 3 | Right: FreshBake client page → **Start conversation** | "This is FreshBake, a client three weeks in. Their page carries the agency's name, not ours." | greeting spoken, mic starts listening |
| 4 | Say: **"How's the app going?"** | | "…the Login page is finished, the Menu catalog is eighty percent done…" |
| 5 | Say: **"Can you add live GPS tracking for the drivers?"** | | filler, then "outside your Phase 1 plan… logged a change request for live GPS tracking", and a pink tag appears |
| 6 | Say: **"No wait, I meant push notifications."** | "Speech gets misheard and clients change their minds, so it can undo." | cancel + re-log; the tag changes |
| 7 | **End conversation** → look left | "The PM never took the call…" | within about 3 s the pink slip drops in: hours × $95 = cost, with the client's words |
| 8 | **Approve & send quote** → look right | "…and the agency didn't give away a week of free work." | stamp; the client page shows "Quote sent · $X" |
| 9 | Right: start a new conversation, say **"Can we get push notifications?"** | "It remembers across calls." | "already requested, and a quote of … dollars has been sent" |
| 10 | Open the `/agency/harbor` tab | "Many agencies, one product. Harbor Labs sees only its own client." | only "Video consultations", no FreshBake |
| 11 | One slide | architecture (where Bedrock and Hey Koala sit) + business model | |

## If something goes wrong

| Problem | Do this |
|---|---|
| Mic not picking up, or the room is noisy | Type the same sentences in the box and press Send. It's the same tools and the same result. Say "voice or text, same brain". |
| It misheard the feature | Use the **Undo** button on the tag, or say "no, that's not what I said". That's a feature, so show it. |
| "Sorry, could you repeat that?" | The LLM timed out or hit a rate limit. Repeat the sentence once; if it happens again, switch to typing. |
| The slip doesn't appear | Wait for the 3 s poll; refresh the dashboard once. |
| Total Wi-Fi failure | Restart the server with `LLM_MODE=mock` (keyword brain; the demo script still works). |
| Wrong state on screen | Stop the server, `python -m app.seed --reset`, restart (about 15 s), and re-copy the client link (it changes on reset). |
